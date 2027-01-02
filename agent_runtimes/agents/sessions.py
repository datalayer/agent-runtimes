# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The session API: an agent's sessions over the wire.

The lifecycle — start, message, press, settings change, stop and
resume — for the sessions of an agent whose agent runs on this
runtime, each streamed as the AG-UI events the chat already reads. The routes
are `agent_runtimes.routes.agentspecs`'; this module is what they drive.

A session is one conversation of one caller with one agent, addressed
``<AGENT_ULID>:<SESSION_ULID>``: its uid is its AG-UI thread, and its history
is the session's `Conversation`, kept by the agent's sessions capability
(:mod:`agent_runtimes.sessions`) — in files on a machine, in the runtime
process on Datalayer. A `LiveSession` holds the conversation while the
session is open on this runtime: an agent's turn is run with the store
holding the history (the AG-UI adapter loads and saves it), a Python
agent's turn appends what was said and saves it as the turn ends.
It is opened on the agent the platform made for the agent —
`POST /api/v1/runtime-agents` with its ``agentspec`` and ``agentspec_instance`` — and runs
as that agent does: a deployment's as its agent's principal, a
Preview's as the person.

What answers depends on how the agent was written:

- **A spec** (or a Canvas): every turn is a run of its agent, through the
  agent's own AG-UI app — the rules, checks and record it was made with
  decide, as for any AG-UI client.
- **Python** (an ``app.py`` of the catalogue): its code reacts,
  through an `AgentspecHost` whose channel is this session — what it sends and
  streams, its steps and what it asks are AG-UI events, and ``session.agent``
  is the agent the runtime made, with its tools and its rules.

A file given with a run is the session's: an agent with a shell
has it put in its sandbox, where its agent reads it in code, whatever its
type and size; one without a shell is given a text file in the message, and
refused anything else, in a sentence. A file asked by an agent's code
(``session.ask(FileQuestion(...))``) is answered by a file given — before or
after it is asked.

The actions of its code are typed: each declared with the
model of its payload (``interface.actions``), pressable only with a token
this session minted — on a display its code showed, or on the agent's
own (`AGENT_DISPLAY`, `LiveSession.offered`) — checked before its code runs,
and never said to the model.

What the code shows besides its text — what its answers show, its steps,
its elements, its messages' authors, its window messages — is said as
``reactor.ui`` ops on the session's ui socket (`UI_HUB`, RU-W),
and so is every message a turn added, once it ended (`SAID_KEY`): each
person connected to the session — its opener, the agent's owner who joined
it — reads what the others said and what the agent answered them,
and the presses of what they offer come up it, checked, each waiting for the
run that names it (``forwardedProps.agent.press``).

When the code asks the person something, the stream ends on the question —
the question in words, its display on the ui socket (an ``ask`` op offering
``reactor.answer``), and ``RUN_FINISHED`` whose result is
``{asking}`` — and the session
waits: a press of what it offered answers it (a message, text or a choice,
from a client of the session API; a settings change, a form), a file given
a file; the rest of the turn is streamed on that answer's
request.
"""

from __future__ import annotations

import asyncio
import base64
import contextvars
import hashlib
import json
import logging
import re
import secrets
import time
import traceback
import uuid
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import (
    Any,
    AsyncIterator,
    Awaitable,
    Callable,
    Deque,
    Dict,
    List,
    Mapping,
    NamedTuple,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from pydantic import BaseModel
from pydantic_ai.conversation import Conversation
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
from reactor.ui import (
    ANSWER_ACTION,
    ActionRegistry,
    Answer,
    AskOp,
    Display,
    MetaOp,
    PatchOp,
    RemoveOp,
    ShowOp,
    UiAction,
    UiActionBusy,
    UiActionPayloadInvalid,
    UiActionRefused,
    UiOp,
    UnknownUiAction,
    WindowBody,
    WindowOp,
    display_type,
)
from reactor.ui.files import UiFiles
from reactor.ui.ws import UiHub

from agent_runtimes.agents.agent import SessionAgent
from agent_runtimes.agents.callers import Caller
from agent_runtimes.agents.components import AnswerShows, answer_actions
from agent_runtimes.agents.composer import mode_choice, profile_choice, run_effect
from agent_runtimes.agents.forms import field_title, form_fields
from agent_runtimes.agents.header import header_instructions
from agent_runtimes.agents.host_user import HostUser, reads_user, signed_host_context
from agent_runtimes.agents.page_tools import PageCalls
from agent_runtimes.agents.pages import AGENT_PAGE, page_values
from agent_runtimes.agents.record import (
    AgentRecorder,
    agent_recorder,
    agentspec_uid_of_runtime_agent,
    runtime_runs_on,
    session_kind,
)
from agent_runtimes.agents.session import (
    ChoiceQuestion,
    Closed,
    Delta,
    Event,
    FileQuestion,
    FormQuestion,
    Interrupted,
    InvalidAnswer,
    Message,
    PageShown,
    Question,
    Removed,
    Said,
    Session,
    Shown,
    Step,
    StepDelta,
    TextQuestion,
    UploadedFile,
    WindowMessage,
    _checked,
    form_values,
    shown_step,
)
from agent_runtimes.agents.speech import HeardSpeech
from agent_runtimes.agents.switches import ConversationSwitches
from agent_runtimes.agents.uploads import (
    given_refused,
    media_part,
    seen_whole,
)
from agent_runtimes.context.identities import get_request_user_jwt
from agent_runtimes.guardrails.common import GuardrailBlockedError, imported
from agent_runtimes.guardrails.credentials import cut, redact
from agent_runtimes.sessions import (
    SessionInfo,
    SessionsCapability,
    SessionsRefused,
    saving_elsewhere,
    sessions_of,
    turns_of,
)
from agent_runtimes.sessions import events as session_events
from agent_runtimes.sessions.authors import (
    AUTHOR_KEY,
    asks,
    author_of,
    author_said,
    enter_posting,
    posting_as,
    stamp_asked,
)
from agent_runtimes.sessions.capability import ulid_or_refused
from agent_runtimes.sessions.presence import AWAY_KEY, PRESENCE_KEY, SessionPresence
from agent_runtimes.sessions.refused import REFUSED
from agent_runtimes.sessions.stopped import (
    KeptTurn,
    Progress,
    Stopped,
    TurnKept,
    cut_answer,
    question_to_name,
    stopped_of,
    what_is_kept,
)
from agent_runtimes.types import AgentRecordSpec, AgentSpec
from agent_runtimes.voice import VOICE_INTERRUPTED_EVENT, VOICE_SAY_EVENT
from agent_runtimes.voice import heard as heard_input

logger = logging.getLogger(__name__)

#: The largest file a session takes.
MAX_FILE_BYTES = 25 * 1024 * 1024

#: The most of a text file a message carries, for an agent without a
#: shell: about thirty thousand tokens.
MAX_TEXT_CHARACTERS = 120_000

#: Where a session's files are put in its sandbox: ``files/<session>/<name>``.
FILES_DIR = "files"

#: A session's name is at most this long.
NAME_LIMIT = 200

#: A name taken from the first turn's first line is cut here.
FIRST_LINE_NAME = 60


def first_line_name(text: str) -> str:
    """The first turn's first line, cut at 60 characters: a session's name until it is given one."""
    line = next(
        (part.strip() for part in str(text or "").splitlines() if part.strip()), ""
    )
    return line[:FIRST_LINE_NAME]


#: A session's states: `open` (held by a runtime, a turn may run) or
#: `paused` (nothing runs until it is resumed). An ended session is deleted
#: and has no state. `stopped` is not one, and is refused wherever a state
#: is read (`check_state`). The runtime's run end `stopped`
#: (`record.RUN_ENDS`) is another vocabulary, untouched.
STATES = ("open", "paused")

#: The turn phases of an `open` session: the runtime's, said as
#: `turn` beside `state`, never a state of the record.
TURNS = ("idle", "running", "waiting")


def check_state(word: str) -> str:
    """A state word as the API takes it; refused in a sentence when it is not one."""
    if word not in STATES:
        raise SessionRefused(
            422, f"There is no session state {word!r}: one of {', '.join(STATES)}."
        )
    return word


#: The kinds of file read as text, besides ``text/*``.
TEXT_TYPES = frozenset(
    {
        "application/json",
        "application/xml",
        "application/yaml",
        "application/x-yaml",
        "application/csv",
    }
)

#: The extensions read as text whatever type the browser gives.
TEXT_EXTENSIONS = re.compile(r"\.(csv|tsv|txt|md|json|jsonl|xml|ya?ml|log)$", re.I)


#: Said to somebody a session is shared with who answers what another
#: person's turn asks: a question, an approval, a step-up.
NOT_YOURS_TO_ANSWER = (
    "This session waits for an answer to a turn you did not post: the person "
    "who posted it, the session's person or the agent's owner answers it."
)


class SessionRefused(Exception):
    """What the session API will not do: its HTTP status, and why in a sentence."""

    def __init__(self, status: int, reason: str):
        """Keep the status and the sentence."""
        self.status = status
        self.reason = reason
        super().__init__(reason)


class SessionBusy(SessionRefused):
    """A session whose turn runs, or waits for somebody: it takes no other now."""

    def __init__(self, reason: str):
        """Keep the sentence: a busy session is a 409."""
        super().__init__(409, reason)


# --- files ---------------------------------------------------------------------


def _file_name(name: str) -> str:
    """A file's own name, without a directory, safe as a path in a sandbox."""
    base = PurePosixPath(name.replace("\\", "/")).name.strip()
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", base)
    if not safe or set(safe) <= {"."}:
        raise SessionRefused(422, f"“{name}” is not a file's name.")
    return safe


def owner_of(caller: Caller) -> Tuple[str, str, str]:
    """Who a file uploaded is kept for: the caller, as a
    session tells its own apart (`LiveSession.answers_to`).
    """
    return (caller.kind, caller.uid, caller.visit)


def given_files(
    raw: Any, *, scope: str, owner: Tuple[str, str, str]
) -> List[UploadedFile]:
    """The files a run names, by the refs their upload answered: each read back from `UI_FILES`, for whoever uploaded it in this
    conversation. A file's bytes never ride in the run.

    Raises
    ------
    SessionRefused
        For what is not a list of refs (422) — a file's bytes in a
        ``data_url`` among it — or a ref not kept here for this caller and
        conversation (404).
    """
    from reactor.ui import FileRef
    from reactor.ui.files import UiFileError

    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SessionRefused(422, "What was given as files is not a list of files.")
    files: List[UploadedFile] = []
    for index, item in enumerate(raw):
        if isinstance(item, Mapping) and "data_url" in item:
            raise SessionRefused(
                422,
                f"File {index + 1} carries its bytes: a file is uploaded first "
                "(POST /api/v1/agents/agents/{agent}/files), and a run names its ref.",
            )
        try:
            ref = FileRef.model_validate(item)
        except ValueError:
            raise SessionRefused(
                422,
                f"File {index + 1} is not a file's ref ({{ref, name, media_type}}).",
            ) from None
        try:
            stored = UI_FILES.resolve(scope, ref, owner)
        except UiFileError as refused:
            raise SessionRefused(refused.status_code, str(refused)) from None
        files.append(
            UploadedFile(_file_name(stored.name), stored.media_type, stored.content)
        )
    return files


def is_text(file: UploadedFile) -> bool:
    """Whether a file is read as text."""
    return (
        file.media_type.startswith("text/")
        or file.media_type in TEXT_TYPES
        or bool(TEXT_EXTENSIONS.search(file.name))
    )


def text_in_words(file: UploadedFile) -> str:
    """A text file in a message, its contents fenced — or why it cannot go."""
    if not is_text(file):
        raise SessionRefused(
            422,
            f"{file.name} is not a text file, and the agent has no computer "
            "to read it in: a file that is not text reaches an agent whose "
            "permissions turn its shell on.",
        )
    try:
        text = file.content.decode("utf-8")
    except UnicodeDecodeError:
        raise SessionRefused(422, f"{file.name} is not UTF-8 text.") from None
    if len(text) > MAX_TEXT_CHARACTERS:
        raise SessionRefused(
            413,
            f"{file.name} is too long to send in a message: {len(text):,} characters, "
            f"at most {MAX_TEXT_CHARACTERS:,}; an agent whose permissions turn "
            "its shell on reads it in its sandbox instead.",
        )
    fence = "~~~~" if "```" in text else "```"
    body = text[:-1] if text.endswith("\n") else text
    return (
        f"The file {file.name} ({file.media_type or 'text'}):\n{fence}\n{body}\n{fence}"
    )


def _sandbox_of(agent_id: str) -> Any:
    """The sandbox an agent runs its code in: its own, else the runtime's."""
    from agent_runtimes.services.code_sandbox_manager import get_code_sandbox_manager

    manager = get_code_sandbox_manager()
    return manager.get_agent_sandbox(agent_id) or manager.get_managed_sandbox()


def put_in_sandbox(agent_id: str, session_uid: str, file: UploadedFile) -> str:
    """Put a file in the agent's sandbox; where it is, relative to where its code runs.

    Raises
    ------
    SessionRefused
        When the sandbox does not have it afterwards.
    """
    path = f"{FILES_DIR}/{session_uid}/{file.name}"
    sandbox = _sandbox_of(agent_id)
    try:
        sandbox.files.write_bytes(path, file.content)
        there = sandbox.files.exists(path)
    except Exception as error:  # noqa: BLE001 - said, never let through
        raise SessionRefused(
            502, f"{file.name} could not be put in the sandbox: {error}"
        ) from None
    if not there:
        raise SessionRefused(502, f"{file.name} could not be put in the sandbox.")
    return path


def placed_in_words(file: UploadedFile, path: str) -> str:
    """What the agent is told of a file put in its sandbox."""
    return (
        f"The file {file.name} ({file.media_type or 'a file'}, {len(file.content):,} "
        f"bytes) is in your sandbox at {path}: read it in code."
    )


# --- what an agent's code asks, in words -------------------------------------


def question_of(question: Question) -> Dict[str, Any]:
    """A question as the ``agent.ask`` event carries it."""
    if isinstance(question, ChoiceQuestion):
        return {
            "kind": "choice",
            "prompt": question.prompt,
            "options": list(question.options),
        }
    if isinstance(question, FileQuestion):
        return {
            "kind": "file",
            "prompt": question.prompt,
            "accept": list(question.accept),
            "max_bytes": question.max_bytes,
        }
    if isinstance(question, FormQuestion):
        return {
            "kind": "form",
            "prompt": question.prompt,
            "schema": dict(question.schema),
        }
    return {"kind": "text", "prompt": question.prompt}


def question_in_words(question: Question) -> str:
    """A question as the person reads it in the conversation."""
    if isinstance(question, ChoiceQuestion):
        return f"{question.prompt} ({' or '.join(question.options)})"
    if isinstance(question, FileQuestion):
        accepted = ", ".join(question.accept) or "any file"
        return f"{question.prompt} (a file: {accepted})"
    if isinstance(question, FormQuestion):
        labels = ", ".join(
            field_title(question.schema, name) for name in form_fields(question.schema)
        )
        return f"{question.prompt} ({labels})"
    return question.prompt


# --- AG-UI ---------------------------------------------------------------------


def _encode(event: Any) -> str:
    """An AG-UI event as a server-sent event."""
    from ag_ui.encoder import EventEncoder

    return str(EventEncoder().encode(event))


def _sse_events(buffer: str) -> Tuple[List[Dict[str, Any]], str]:
    """The whole events in a piece of an SSE stream, and what is left of it."""
    events: List[Dict[str, Any]] = []
    while "\n\n" in buffer:
        block, buffer = buffer.split("\n\n", 1)
        data = "\n".join(
            line[len("data:") :].lstrip()
            for line in block.splitlines()
            if line.startswith("data:")
        )
        if not data:
            continue
        try:
            parsed = json.loads(data)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            events.append(parsed)
    return events, buffer


def _text_of(content: Any) -> str:
    """A message's text: a string; AG-UI parts, their ``text`` parts; a
    prompt's pieces as the conversation keeps them, its strings (a file's
    bytes beside them are not words).
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            piece
            for piece in (
                part
                if isinstance(part, str)
                else str(part.get("text") or "")
                if isinstance(part, Mapping) and part.get("type") == "text"
                else ""
                for part in content
            )
            if piece
        )
    return ""


def _new_id() -> str:
    """A new id of a message, a run or a row."""
    return uuid.uuid4().hex


def new_session_uid() -> str:
    """A new session's uid: a ULID, wherever it is minted."""
    from agent_runtimes.sessions import new_session_uid as minted

    return minted()


# --- Python agents on a runtime -----------------------------------------------

_CODE: Dict[Tuple[str, str], Any] = {}

#: The agents whose code this process was given to run, beside the
#: catalogue's, by id and version.
_SERVED: Dict[Tuple[str, str], Any] = {}

#: The code a deployment's agent on this runtime was given to run, by the
#: agent's id: the ``app.py`` of the version it runs, carried by
#: the deployment and accepted by the create route in its principal's name.
_AGENT_CODE: Dict[str, Any] = {}


def serve_code(application: Any) -> None:
    """Run an agent's code on this runtime: its sessions, at its id and
    version, are reacted to by it (``app.mount``).
    """
    spec = application.spec
    _SERVED[(spec.id, spec.version)] = application


def serve_agent_code(agent_id: str, application: Any) -> None:
    """Run an agent's code for the sessions of one agent of this
    runtime: the deployment's ``app.py``, as the create route
    accepted it; ``None`` forgets it (the agent deleted).
    """
    if application is None:
        _AGENT_CODE.pop(agent_id, None)
    else:
        _AGENT_CODE[agent_id] = application


def agent_code_toolset(agent_id: str) -> Any:
    """The tools the code an agent was given defines (`serve_agent_code`), as one
    toolset, for its runs outside a session — a company's or a business's turn
    over A2A, which its agent answers alone; a session adds them itself
    (`AgentspecHost`). ``None`` when it was given no code, or code with no tools.
    """
    application = _AGENT_CODE.get(agent_id)
    if application is None:
        return None
    from agent_runtimes.agents.own import own_toolset

    return own_toolset(application.spec, dict(application.tools))


def code_of(app: AgentSpec, agent_id: str = "") -> Any:
    """The `Agent` an agent's code defines, when it is written in Python.

    The code its agent was given (`serve_agent_code`), else one this process
    was given to run (`serve_code`), else an example of the catalogue built
    from its ``app.py`` (`APP_BUILT`), at the version the runtime runs;
    ``None`` for a spec, which its agent answers.
    """
    from agent_runtimes.specs.catalogue import AGENT_BUILT

    given = _AGENT_CODE.get(agent_id) if agent_id else None
    if given is not None:
        return given
    served = _SERVED.get((app.id, app.version))
    if served is not None:
        return served
    if AGENT_BUILT.get(app.id) != "python":
        return None
    key = (app.id, app.version)
    if key not in _CODE:
        import agentspecs.agents

        from agent_runtimes.agents.application import load_agent_file

        path = Path(agentspecs.agents.__file__).parent / app.id / "app.py"
        application = load_agent_file(path)
        _CODE[key] = application if application.spec.version == app.version else None
    return _CODE[key]


#: The display a session offers its code's actions on: the
#: agent itself, its actions declared in its agent spec — what a page's
#: block or a client of the session API presses with their tokens, as a
#: button of a display its code showed presses what that display offered.
AGENT_DISPLAY = "agent"


#: The longest input or output of a step the chat is sent, in characters.
STEP_VALUE_LIMIT = 4000


def _step_value(value: Any) -> Any:
    """A step's input or output as JSON carries it: as it is, or in words."""
    if value is None:
        return None
    try:
        said = json.dumps(value)
    except (TypeError, ValueError):
        return cut(str(value), STEP_VALUE_LIMIT)
    return value if len(said) <= STEP_VALUE_LIMIT else cut(said, STEP_VALUE_LIMIT)


#: The display type of a step of an agent's code.
STEP_DISPLAY_TYPE = "application/vnd.datalayer.agent.step+json"


@display_type(STEP_DISPLAY_TYPE, version=1)
class StepShown(Display):
    """A step of an agent's code, as the page draws it: shown as it
    starts and again as it ends (a ``show`` of the same id), its output
    patched in as it streams. Its id is the step's.
    """

    name: str
    kind: str
    """`run`, `tool`, `model` or `retrieval`."""
    parent_id: Optional[str] = None
    """The step it is nested in."""
    input: Any = None
    output: Any = None
    error: str = ""
    started_at: str
    ended_at: Optional[str] = None

    def text(self) -> str:
        if self.error:
            return f"{self.kind} step {self.name} failed: {self.error}"
        return f"{self.kind} step {self.name}" + (
            " ended" if self.ended_at else " running"
        )

    @classmethod
    def of(cls, step: Step) -> "StepShown":
        """A step, already shown (`shown_step`), as its display."""
        return cls(
            id=step.id,
            name=step.name,
            kind=step.kind,
            parent_id=step.parent_id,
            input=_step_value(step.input),
            output=_step_value(step.output),
            error=step.error,
            started_at=step.started_at.isoformat(),
            ended_at=step.ended_at.isoformat() if step.ended_at else None,
        )


#: The display type of what an agent's code asks.
QUESTION_DISPLAY_TYPE = "application/vnd.datalayer.agent.question+json"


@display_type(QUESTION_DISPLAY_TYPE, version=1)
class QuestionShown(Display):
    """What the code asks, under the message that asks it in words: shown by
    an ``ask`` op, offering ``reactor.answer`` — the choice as buttons, the
    words as a field, a form as its fields, a file as the ref its upload
    answered. Answered, it says what answered it and offers
    nothing.
    """

    message_id: str
    kind: str
    """``text``, ``choice``, ``file`` or ``form``."""
    prompt: str
    options: List[str] = []
    accept: List[str] = []
    max_bytes: Optional[int] = None
    form: Dict[str, Any] = {}
    """A form's JSON Schema, for a form."""
    answered: Optional[str] = None
    """What answered it, in words; none while it waits."""

    def text(self) -> str:
        return self.prompt + (f" — {self.answered}" if self.answered else "")

    @classmethod
    def of(
        cls, display_id: str, message_id: str, question: Question
    ) -> "QuestionShown":
        asked = question_of(question)
        return cls(
            id=display_id,
            message_id=message_id,
            kind=asked["kind"],
            prompt=asked["prompt"],
            options=list(asked.get("options") or []),
            accept=list(asked.get("accept") or []),
            max_bytes=asked.get("max_bytes"),
            form=dict(asked.get("schema") or {}),
        )


def answer_in_words(question: Question, answer: Any) -> str:
    """What answered a question, as the person reads it."""
    if isinstance(question, FormQuestion) and isinstance(answer, Mapping):
        return ", ".join(
            f"{field_title(question.schema, key)}: {value}"
            for key, value in answer.items()
        )
    if isinstance(answer, UploadedFile):
        return answer.name
    return str(answer)


#: The window op that hands the page a message of the code's:
#: ``{data}``, what ``session.send_window_message(data)`` said.
WINDOW_MESSAGE = "message"


def _shows_id(message_id: str) -> str:
    """The display of what a message shows."""
    return f"{message_id}-shows"


#: The key of a ``meta`` op's body that carries a message a turn added
#: (`LiveSession.tell_said`): ``{said: {id, role, content, name?, author?},
#: by: <the turn's poster's uid>}``.
SAID_KEY = "said"


#: Who posts the turn the current request drives: set by the route that
#: authorized them (`set_request_poster`), read as a turn starts.
_REQUEST_POSTER: "contextvars.ContextVar[Optional[Caller]]" = contextvars.ContextVar(
    "session_request_poster", default=None
)

#: The channel the current request says it posts from (`sessions.presence.channel_asked`):
#: set by the route, read as a turn starts; ``""`` for none said.
_REQUEST_CHANNEL: "contextvars.ContextVar[str]" = contextvars.ContextVar(
    "session_request_channel", default=""
)


def set_request_channel(said: Optional[str]) -> None:
    """Say the channel the current request posts from, as its client said
    it (`sessions.presence.CHANNEL_HEADER`): read for the session's presence
    as a turn starts. Never who the poster is: that is their token's.
    """
    from agent_runtimes.sessions.presence import channel_asked

    _REQUEST_CHANNEL.set(channel_asked(said) if said else "")


def _may_join(caller: Caller) -> bool:
    """Whether a caller is somebody who joins a session they did not open: a
    person, or a place the session declared (`sessions.channels`, a guest
    only, named by who wrote there).

    Parameters
    ----------
    caller : Caller
        Who called.

    Returns
    -------
    bool
        True for a person or a channel's caller that names somebody.
    """
    return caller.kind in ("person", "channel") and bool(caller.uid)


def set_request_poster(caller: Optional[Caller]) -> None:
    """Say who posts the turns the current request drives.

    The session's creator, or the agent's owner who joined it: the person's
    messages of the turn are stamped with them (`sessions.authors`), and the
    turn's tools act in their name (`LiveSession.acts_as`, set by the same
    route).

    Parameters
    ----------
    caller : Caller or None
        The request's authorized caller; ``None`` says nobody (the turn is
        then its opener's).
    """
    _REQUEST_POSTER.set(caller)


def request_came_from() -> Tuple[str, str]:
    """Whose turn the current request posts and the channel it said.

    Returns
    -------
    tuple of str
        The person's uid (``""`` for a caller that is no person) and the
        channel (`set_request_channel`, ``""`` for none said).
    """
    from agent_runtimes.sessions.asked import CLIENT_CHANNEL

    poster = _REQUEST_POSTER.get()
    person = poster.uid if poster is not None and poster.kind == "person" else ""
    if poster is not None and poster.through:
        return person, CLIENT_CHANNEL
    return person, _REQUEST_CHANNEL.get()


def request_poster(live: "LiveSession") -> Caller:
    """Who posts the turn the current request drives in ``live``: the caller
    its route said (`set_request_poster`), else who opened it.

    Parameters
    ----------
    live : LiveSession
        The session the turn is of.

    Returns
    -------
    Caller
        The turn's poster.
    """
    return _REQUEST_POSTER.get() or live.opened_by


#: What a run of anybody who is not signed in carries into the agent: AG-UI's
#: own input (`RunAgentInput`) and the model it names, which is checked against
#: what the agent offers. Nothing else of the body: what turns the agent's
#: skills, tools or identities on or off is the agent's, shared by every
#: conversation with it, and no visitor's to set.
VISITORS_RUN_KEYS = frozenset(
    {
        "threadId",
        "runId",
        "parentRunId",
        "state",
        "messages",
        "tools",
        "context",
        "forwardedProps",
        "model",
    }
)


def run_body_of(body: Mapping[str, Any], poster: Any) -> Dict[str, Any]:
    """The run a poster's body carries: whole for a person signed in or the
    machine itself; for anybody else (a visitor, an embed's or a host's, a
    channel, a principal) only :data:`VISITORS_RUN_KEYS`.

    Parameters
    ----------
    body : Mapping
        The AG-UI run as the chat sent it.
    poster : Caller
        Who posts the turn (`request_poster`).

    Returns
    -------
    dict
        The run's body, as the agent is given it.
    """
    if getattr(poster, "kind", "") in ("person", "local"):
        return dict(body)
    return {key: value for key, value in body.items() if key in VISITORS_RUN_KEYS}


# --- the session ----------------------------------------------------------------


@dataclass
class LiveSession:
    """A session on this runtime: what the routes of the session API act on."""

    uid: str
    agent_id: str
    app: AgentSpec
    instance: Dict[str, Any]
    """What the platform runs: ``agentspec_uid``, ``deployment_uid``, ``version``."""
    opened_by: Caller
    acts_as: Dict[str, str]
    """In whose name it runs: ``{kind: principal, uid, deployment_uid}`` or ``{kind: person, uid}``."""
    recorder: AgentRecorder
    sessions: SessionsCapability
    """Its agent's sessions: where its conversation is kept."""
    history: Conversation
    """Its conversation, as loaded from the store: what a turn continues."""
    info: SessionInfo
    """What the store says of it: its address, locality, scope, name, state, turns, usage."""
    settings: Dict[str, Any] = field(default_factory=dict)
    modes: Dict[str, str] = field(default_factory=dict)
    """The option of each of its modes the person is in, as the last run said."""
    profile: str = ""
    """The profile the conversation is with; ``""`` until one is said, then kept."""
    user: Optional[HostUser] = None
    """Embedded, the user the host's server signed: who `host_context` says, and its code's user."""
    state: str = "open"
    """One of `STATES`: open or paused."""
    turn: str = "idle"
    """One of `TURNS`: what the runtime does in an open session — idle, running, waiting for an answer."""
    name: str = ""
    """The person's name for it, else the first turn's first line; ``""`` until one is."""
    runs_on: Dict[str, Any] = field(default_factory=dict)
    """Where it runs: `{kind: runtime, uid}` here; a team seat's says `{kind: team_run, execution_id, seat}`."""
    bound_agent: str = ""
    """The agentspec a swap bound; ``""`` until one, then the session's `agent`."""
    files: List[Dict[str, Any]] = field(default_factory=list)
    """The files given, each ``{name, type, size, path}`` (``path`` in the sandbox, or ``""``)."""
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    resumed: bool = False
    remembered: Dict[str, Any] = field(default_factory=dict)
    """What its last pause gave its agent's memory: ``{saved, turns}``, with ``refused`` when it took nothing, or ``{}`` without memory."""
    remembered_turns: int = 0
    """How many of its turns its agent's memory was given already."""
    switches: ConversationSwitches = field(default_factory=ConversationSwitches)
    """What the conversation switched of its agent's MCP tools and skills: in force during its turns alone (`agents.switches`)."""

    # The code's, for an agent written in Python.
    host: Any = None
    session: Optional[Session] = None

    _task: Optional[asyncio.Task[Any]] = field(default=None, init=False, repr=False)
    #: While its pause runs (`stop`): what runs is cancelled and its memory
    #: given the conversation before it says ``paused`` — no turn is taken
    #: meanwhile, and no second pause.
    _pausing: bool = field(default=False, init=False, repr=False)
    _queue: Optional[asyncio.Queue[Optional[str]]] = field(
        default=None, init=False, repr=False
    )
    _run_id: str = field(default="", init=False, repr=False)
    #: Whether the turn under way goes on when its reader leaves (`turn_goes_on`).
    _goes_on: bool = field(default=False, init=False, repr=False)
    _question: Optional[Question] = field(default=None, init=False, repr=False)
    _answer: Optional[asyncio.Future[Any]] = field(default=None, init=False, repr=False)
    _unasked: List[UploadedFile] = field(default_factory=list, init=False, repr=False)
    _ui_actions: Optional[ActionRegistry] = field(default=None, init=False, repr=False)
    _presses: Dict[str, UiAction] = field(default_factory=dict, init=False, repr=False)
    _asked: Optional[QuestionShown] = field(default=None, init=False, repr=False)
    """The question waiting, as the page was shown it."""
    """Presses checked on the ui socket, waiting for the run that runs them (RU-W)."""
    _sent_settings: Dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _streamed: Dict[str, List[str]] = field(
        default_factory=dict, init=False, repr=False
    )
    _elements: Dict[str, Shown] = field(default_factory=dict, init=False, repr=False)
    """The elements open in a side panel or on a page: drawn again on a resume."""
    _steps: Dict[str, Step] = field(default_factory=dict, init=False, repr=False)
    """The steps running, by id, with what they streamed so far."""
    _said: Optional[Dict[str, str]] = field(default=None, init=False, repr=False)
    """What its code said in a turn recorded as a run of its own, by message id."""
    _page_calls: PageCalls = field(default_factory=PageCalls, init=False, repr=False)
    """What its last run asked of the page, and what failed in the turn (`page_tools`)."""
    _unsaved: bool = field(default=False, init=False, repr=False)
    """Whether `history` holds messages the store does not: said by its code, saved as the turn ends."""
    _originals: Dict[int, Any] = field(default_factory=dict, init=False, repr=False)
    """The stored message behind each one `_stamped` with the agent that had its turn, by id."""
    _forwarded: bool = field(default=False, init=False, repr=False)
    """Whether an agent's run saved the conversation through the store: `history` is loaded again as the turn ends."""
    #: The turns a protocol's own adapter runs now (`chat_turn`), by their
    #: run: what `_close` cancels and waits for, as it does `_task`.
    _chat_runs: Dict[str, "ChatTurn"] = field(
        default_factory=dict, init=False, repr=False
    )
    """How many turns a protocol's own adapter runs now (`chat_turn`)."""
    _turn_via: str = field(default="", init=False, repr=False)
    _joiners: Set[str] = field(default_factory=set, init=False, repr=False)
    """The persons the agent's owner check let join it (`joined_by`): they press in it on the ui socket too."""
    _guests: Set[str] = field(default_factory=set, init=False, repr=False)
    """The persons it is shared with who joined it (`joined_by`, shared): they read it and post in it, and answer only what their own turn asks."""
    _turn_poster_uid: str = field(default="", init=False, repr=False)
    """The uid of the person who posted the turn under way, or the last one: who else may answer what it asks (`may_answer`)."""
    _opener_token: str = field(default="", init=False, repr=False)
    """Its opener's own token, from their latest request: what a turn another person posts remembers with (`memory_token`)."""
    """Which way the turn under way came, when not its opener's own (`via_of_caller`): spoken, ``voice``."""

    # --- what the session is -----------------------------------------------------

    @property
    def agent_uid(self) -> str:
        """The ULID of the session's agent."""
        return self.sessions.agent_uid

    @property
    def address(self) -> str:
        """The session's address: ``<AGENT_ULID>:<SESSION_ULID>``."""
        return self.sessions.address_of(self.uid)

    @property
    def scope(self) -> str:
        """Whose it is in the store: who opened it (`scope_of`)."""
        return scope_of(self.opened_by)

    @property
    def messages(self) -> List[Any]:
        """The messages of the session's conversation, Pydantic AI's."""
        return self.history.messages

    @property
    def turns(self) -> int:
        """The person's turns so far."""
        return turns_of(self.history.messages)

    @property
    def deployment_uid(self) -> str:
        """The deployment it runs as, or ``""`` for a Preview."""
        return str(self.instance.get("deployment_uid") or "")

    @property
    def kind(self) -> str:
        """What it is a session of: an ``agent`` or a ``runtime-agent`` (`session_kind`)."""
        return session_kind(self.instance.get("agentspec_uid"))

    @property
    def user_id(self) -> Optional[str]:
        """Who its code's ``session.opened_by`` is: the user the host signed, else who opened it."""
        if self.user is not None:
            return self.user.sub
        return self.opened_by.uid or None

    @property
    def written_in_python(self) -> bool:
        """Whether its agent's code reacts to it."""
        return self.host is not None

    @property
    def harness(self) -> Optional[str]:
        """The harness its agent runs on, when it is one; ``None`` otherwise."""
        shield = self._shield()
        return str(shield.harness.id) if shield is not None else None

    @property
    def agent_spec(self) -> str:
        """The agentspec bound to its agent now: what the record's ``agent`` names."""
        if self.bound_agent:
            return self.bound_agent
        from agent_runtimes.routes.agents import get_stored_agent_spec

        stored = get_stored_agent_spec(self.agent_id) or {}
        return str(stored.get("agent_spec_id") or self.agent_id)

    def allow_always_count(self) -> int:
        """How many *always* answers the harness keeps for this session: the
        Shield's own session rules, which go with its process on a swap.
        """
        shield = self._shield()
        if shield is None:
            return 0
        acp = shield._acp_of.get(self.uid)
        state = shield.sessions.get(acp) if acp else None
        return len(getattr(state, "session_rules", []) or []) if state else 0

    def swap_target(self, agent: str) -> Dict[str, Any]:
        """What a swap to ``agent`` would bind: the agentspec, its
        name, its harness and the harness's capabilities table — a framework
        agent's is empty; refused while a turn runs or the harness is still
        loading its session (409), for an agentspec the runtime does not
        know (404), for the agent already bound (409), and when the settings
        do not fit the target agent's inputs (422).
        """
        from agent_runtimes.specs.agents.agents import get_agent_spec
        from agent_runtimes.specs.harnesses import HARNESS_CATALOGUE

        if self.state != "open":
            raise SessionRefused(
                409,
                f"Session {self.uid} is {self.state}: "
                + (
                    "resume it, then swap."
                    if self.state == "paused"
                    else "an ended session is cloned, not swapped."
                ),
            )
        if self.turn in ("running", "waiting"):
            turns = self.turns
            raise SessionRefused(
                409,
                f"Session {self.uid} is answering turn {turns}: swap it when the turn is over, or interrupt it first."
                if self.turn == "running"
                else f"Session {self.uid} is waiting for an answer to turn {turns}: answer it, or stop the session, then swap.",
            )
        shield = self._shield()
        if shield is not None and self.uid in getattr(shield, "loading", set()):
            raise SessionRefused(
                409,
                f"Session {self.uid}: {shield.harness.name} is still loading its session; swap it once it is loaded.",
            )
        spec = get_agent_spec(agent)
        if spec is None:
            raise SessionRefused(
                404, f"There is no agentspec {agent!r} on this runtime to swap to."
            )
        if spec.id == self.agent_spec:
            raise SessionRefused(409, f"Session {self.uid} is with {spec.id} already.")
        harness_id = str(getattr(spec, "harness", "") or "")
        harness = HARNESS_CATALOGUE.get(harness_id)
        try:
            form_values(self.app.interface.settings, dict(self.settings))
        except InvalidAnswer as wrong:
            raise SessionRefused(
                422,
                f"The settings of {self.uid} do not fit {spec.name}: {wrong} — change the settings, then swap.",
            ) from None
        return {
            "agent": spec.id,
            "name": harness.name if harness is not None else str(spec.name or spec.id),
            "harness": harness.id if harness is not None else None,
            "capabilities": harness.capabilities.model_dump(mode="json")
            if harness is not None
            else {},
            "model": str(getattr(spec, "model", "") or ""),
        }

    async def swapped_to(
        self, target: Mapping[str, Any], carried: Any
    ) -> Dict[str, Any]:
        """After the rebind: the new agent is the session's, the
        sentence is appended to the conversation — the new agent reads it
        with its first turn — and the swap is answered.
        """
        self.bound_agent = str(target["agent"])
        if carried.said:
            self._said_by_agent(
                _new_id(), carried.said, name=self.app.name, agent=self.bound_agent
            )
        await self._sync()
        return {
            "uid": self.uid,
            "address": self.address,
            "agent": self.bound_agent,
            "harness": target.get("harness"),
            "state": self.state,
            "said": carried.said,
            "carried": dict(carried.carried),
            "dropped": dict(carried.dropped),
        }

    @property
    def agent_name(self) -> str:
        """What its agent is called, for a sentence: the harness's name, else the agentspec's."""
        shield = self._shield()
        if shield is not None:
            return str(shield.harness.name)
        from agent_runtimes.routes.agents import get_stored_agent_spec

        stored = get_stored_agent_spec(self.agent_id) or {}
        return str(stored.get("name") or self.agent_spec)

    @property
    def capabilities(self) -> Dict[str, Any]:
        """Say its harness's capabilities table, or ``{}`` for a framework agent."""
        shield = self._shield()
        if shield is None:
            return {}
        return shield.harness.capabilities.model_dump(mode="json")

    def facts(self) -> Dict[str, Any]:
        """The session's shape as its record says it."""
        return {
            "agent": self.agent_spec,
            "harness": self.harness,
            "runs_on": dict(self.runs_on),
            # The record's contract with ai-agents' threads keeps its `title` key.
            "title": self.name,
        }

    # --- the rules while running --------------------------------

    def _shield(self) -> Any:
        """The harness this session's agent runs on, when it is one (an ``ACPAgent``)."""
        from agent_runtimes.adapters.acp_agent import ACPAgent
        from agent_runtimes.routes.agents import _agents

        held = _agents.get(self.agent_id)
        agent = held[0] if held else None
        return agent if isinstance(agent, ACPAgent) else None

    def rules_in_force(self) -> Dict[str, Any]:
        """What decides this session now: the policies strictest first, and the person's own rules.

        A harness session answers from the Shield's own state (its documents
        from IAM, the agent's, the session's with every rule a person
        added); any other session answers the policies the runtime holds and
        the rules of this session.
        """
        from agent_runtimes.guardrails.managed_policies import runtime_policies
        from agent_runtimes.guardrails.session_rules import session_rules
        from agent_runtimes.guardrails.shield_policy import policies_in_force

        shield = self._shield()
        if shield is not None:
            answered = shield.rules_in_force_of(self.uid)
            if answered is not None:
                return {
                    "uid": self.uid,
                    "harness": shield.harness.id,
                    "managed": runtime_policies().is_managed,
                    **answered,
                }
        from agent_runtimes.guardrails.shield_policy import deployment_spend_limit
        from agent_runtimes.models.models import agentspec_instance_of

        try:
            policies = policies_in_force(
                self.app,
                spend_limit=deployment_spend_limit(
                    agentspec_instance_of(self.agent_id)
                ),
            )
            unavailable = None
        except Exception as refused:  # noqa: BLE001 - said, not hidden: nothing is decided
            policies, unavailable = [], str(refused)
        return {
            "uid": self.uid,
            "harness": None,
            "managed": runtime_policies().is_managed,
            "policies": [
                json.loads(policy.model_dump_json(exclude_none=True))
                for policy in policies
            ],
            "session_rules": session_rules().as_values(self.uid),
            "unavailable": unavailable,
        }

    async def add_rule(self, data: Any) -> Dict[str, Any]:
        """A rule the person adds or tightens on this session: in force at
        once, kept with the session for a resume, gone with it.
        """
        from agent_shield.rules.bridge import rules_policy
        from agent_shield.rules.session import SessionRuleRefused, rule_from

        from agent_runtimes.agents.rules import as_read
        from agent_runtimes.guardrails.session_rules import (
            above_a_session,
            session_rules,
        )

        try:
            rule = rule_from(data)
            session_rules().add(
                self.uid,
                rule,
                agent=rules_policy(as_read(self.app)),
                above=above_a_session(),
            )
        except SessionRuleRefused as refused:
            raise SessionRefused(422, str(refused)) from None
        except Exception as refused:  # noqa: BLE001 - IAM unreadable: nothing is tightened under nothing
            raise SessionRefused(503, str(refused)) from None
        self.recorder.start(self.uid, facts=self.facts())
        self.recorder.ruled(
            self.uid, rule=json.loads(rule.model_dump_json(exclude_none=True))
        )
        # With the session: a resume has the rule again.
        await self._sync()
        return self.rules_in_force()

    async def remove_rule(self, name: str) -> Dict[str, Any]:
        """Take a session rule back."""
        from agent_shield.rules.session import SessionRuleRefused

        from agent_runtimes.guardrails.session_rules import session_rules

        try:
            session_rules().remove(self.uid, name)
        except SessionRuleRefused as refused:
            raise SessionRefused(404, str(refused)) from None
        self.recorder.start(self.uid, facts=self.facts())
        self.recorder.ruled(self.uid, removed=name)
        await self._sync()
        return self.rules_in_force()

    def _name_from_what_was_asked(self) -> None:
        """The first question's first line as the name, until the person
        gives one: read from the conversation as it is kept, once it was
        answered, so a question a check stopped names nothing.
        """
        question = None if self.name else question_to_name(self.history.messages)
        name = first_line_name(_said_words(question)) if question else ""
        if not name:
            return
        self.name = name
        self.recorder.start(self.uid, facts=self.facts())
        self.recorder.titled(self.uid, title=self.name)
        self.recorder.keep(self.uid)

    async def rename(self, name: str) -> Dict[str, Any]:
        """The person's name for it: at most 200 characters, in the store."""
        try:
            self.info = await self.sessions.rename(self.uid, name)
        except SessionsRefused as refused:
            raise SessionRefused(refused.status, refused.reason) from None
        self.name = self.info.name
        self.recorder.start(self.uid, facts=self.facts())
        self.recorder.titled(self.uid, title=self.name)
        return self.describe()

    def _kept_details(self) -> Dict[str, Any]:
        """What the store keeps of it besides its messages: enough to hold it again after a pause."""
        from agent_runtimes.agent.paused import holder
        from agent_runtimes.guardrails.session_rules import session_rules
        from agent_runtimes.guardrails.session_use import session_uses

        return {
            "state": self.state,
            "turns": self.turns,
            "agent": self.agent_spec,
            "kind": self.kind,
            "agentspec": {"id": self.app.id, "version": self.app.version},
            "instance": {
                "agentspec_uid": str(self.instance.get("agentspec_uid") or ""),
                "deployment_uid": self.deployment_uid,
                "version": int(self.instance.get("version") or 0),
            },
            "opened_by": {
                "kind": self.opened_by.kind,
                "uid": self.opened_by.uid,
                "name": self.opened_by.name,
            },
            "user": self.user.as_value() if self.user is not None else None,
            "settings": dict(self.settings),
            "modes": dict(self.modes),
            "profile": self.profile,
            "files": [dict(item) for item in self.files],
            "rules": session_rules().as_values(self.uid),
            # What it used of its limits: a resume goes on from it.
            "used": session_uses().carried(self.uid, self.agent_id),
            "runs_on": dict(self.runs_on),
            "remembered_turns": self.remembered_turns,
            "python": self.written_in_python,
            # Which agent had each of the person's turns: a swap back compares
            # its own spans (`_stamped`).
            "turn_agents": self._turn_agents(),
            # Which process holds it, on a runtime started by hand: a listing
            # of this machine's sessions tells an open one from one whose
            # process is gone (`agent.paused`).
            **(
                {"held_by": holder()}
                if self.runs_on == {"kind": "runtime", "uid": "local"}
                else {}
            ),
        }

    def _turn_agents(self) -> List[str]:
        """The agent that had each of the person's turns, in order: as the
        messages say it, else as the details kept it, else the one bound now.
        """
        kept = list((self.info.metadata or {}).get("turn_agents") or [])
        said: List[str] = []
        for index, message in enumerate(
            m
            for m in self.history.messages
            if isinstance(m, ModelRequest)
            and any(isinstance(part, UserPromptPart) for part in m.parts)
        ):
            tagged = str((getattr(message, "metadata", None) or {}).get("agent") or "")
            said.append(
                tagged or (kept[index] if index < len(kept) else self.agent_spec)
            )
        return said

    def _stamped(self, messages: List[Any], agents: List[str]) -> List[Any]:
        """The messages, each of the person's turns tagged with the agent that
        had it (``metadata.agent``) when the store's copy says none: a copy,
        the stored message kept behind it for the next save.
        """
        from dataclasses import replace as replaced

        self._originals = {}
        stamped: List[Any] = []
        turn = 0
        for message in messages:
            if isinstance(message, ModelRequest) and any(
                isinstance(part, UserPromptPart) for part in message.parts
            ):
                metadata = dict(getattr(message, "metadata", None) or {})
                if not metadata.get("agent"):
                    # A turn the details knew, by the agent that had it; a new
                    # one, by the agent bound now.
                    had = agents[turn] if turn < len(agents) else self.agent_spec
                    copy = replaced(message, metadata={**metadata, "agent": had})
                    self._originals[id(copy)] = message
                    message = copy
                turn += 1
            stamped.append(message)
        return stamped

    def _unstamped(self) -> Conversation:
        """`history` as the store knows it: the stamped turns replaced by the stored messages."""
        from dataclasses import replace as replaced

        return replaced(
            self.history,
            messages=[
                self._originals.get(id(message), message)
                for message in self.history.messages
            ],
        )

    async def _reload(self) -> None:
        """`history` loaded again from the store, its turns tagged."""
        agents = self._turn_agents()
        loaded = await self.sessions.conversation(self.uid)
        loaded.messages = self._stamped(list(loaded.messages), agents)
        self.history = loaded

    async def _sync(self) -> None:
        """The store brought up to date with the session: the conversation
        loaded again after an agent's run saved it, saved when its code said
        something, the name and the details written when they changed.
        """
        try:
            if self._forwarded:
                self._forwarded = False
                await self._reload()
                self._unsaved = False
                if self.turns != self.info.turns:
                    # A turn the adapter saved: the session was active now.
                    self.info = await self.sessions.touch(self.uid, turns=self.turns)
            if self._unsaved:
                self._unsaved = False
                saved = self._unstamped()
                self.info = await self.sessions.save(saved)
                self.history.revision = saved.revision
                self.history.new_message_index = saved.new_message_index
            self._name_from_what_was_asked()
            if self.name != self.info.name:
                self.info = await self.sessions.rename(self.uid, self.name)
            details = self._kept_details()
            kept = self.info.metadata
            if any(kept.get(key) != value for key, value in details.items()):
                self.info = await self.sessions.set_details(self.uid, **details)
        except SessionsRefused as refused:
            if refused.status == 404:
                # Deleted meanwhile: there is nothing to bring up to date.
                return
            raise SessionRefused(refused.status, refused.reason) from None

    def describe(self) -> Dict[str, Any]:
        """The session as the API says it: what the store says of it
        (`SessionInfo`), and what the runtime holding it adds.
        """
        return {
            **self.info.as_dict(),
            "name": self.name,
            "state": self.state,
            "turns": self.turns,
            "uid": self.uid,
            "kind": self.kind,
            "agent": self.agent_spec,
            "agentspec": {
                "id": self.app.id,
                "version": self.app.version,
                "name": self.app.name,
                "kind": self.app.kind,
            },
            "instance": {
                "agentspec_uid": str(self.instance.get("agentspec_uid") or ""),
                "deployment_uid": self.deployment_uid,
                "version": int(self.instance.get("version") or 0),
            },
            "preview": not self.deployment_uid,
            "acts_as": dict(self.acts_as),
            "opened_by": {"kind": self.opened_by.kind, "uid": self.opened_by.uid},
            "user": self.user.as_value() if self.user is not None else None,
            "turn": self.turn,
            "held": True,
            "harness": self.harness,
            "runs_on": dict(self.runs_on),
            "settings": dict(self.settings),
            "profile": self.profile or None,
            "asking": question_of(self._question) if self._question else None,
            # What its code does, offered with this session's tokens.
            "actions": self.offered(),
            "files": [dict(item) for item in self.files],
            "python": self.written_in_python,
            "started_at": self.started_at,
            "resumed": self.resumed,
            # Its person told the agent's owner reads it (`owner_can_read`).
            **(
                {"owner_can_read": True}
                if owner_can_read(self.instance, self.opened_by)
                else {}
            ),
        }

    def thread(self) -> List[Dict[str, Any]]:
        """The conversation as AG-UI messages, as a snapshot says it: what a
        page reloaded draws again.
        """
        return thread_of(self.history.messages)

    # --- what its code says, in the conversation ----------------------------------

    def _said_by_person(
        self, text: str, message_id: str = "", *, for_others: bool = False
    ) -> None:
        """The person's words, in the conversation, stamped with the turn's
        author (`sessions.authors`); saved as the turn ends.

        One for other agents alone (``for_others``) is kept quoted, as
        another agent's post is (`_kept_for_others`): its own agent's model
        reads it, at its later turns, as data that asks nothing of it;
        people read it as it was said.
        """
        said = ModelRequest(
            parts=[UserPromptPart(text)],
            metadata={"id": message_id or _new_id(), "agent": self.agent_spec},
        )
        stamp_asked([said])
        if for_others:
            _kept_for_others(said, text)
        self.history.messages.append(said)
        self._unsaved = True

    def _said_by_agent(
        self,
        message_id: str,
        text: str,
        *,
        name: str = "",
        shows: Optional[Dict[str, Any]] = None,
        agent: str = "",
    ) -> None:
        """What its code, or a swap, said, in the conversation under the
        message's id: a message said again under its id is that message
        changed. Saved as the turn ends.
        """
        metadata: Dict[str, Any] = {"id": message_id}
        if name:
            metadata["name"] = name
        if shows:
            metadata["shows"] = shows
        if agent:
            metadata["agent"] = agent
        said = ModelResponse(parts=[TextPart(text)], metadata=metadata)
        for index, message in enumerate(self.history.messages):
            if _id_of(message) == message_id:
                self.history.messages[index] = said
                break
        else:
            self.history.messages.append(said)
        self._unsaved = True

    def _say_why_it_stopped(self, stopped: Stopped, turns_before: int) -> None:
        """The agent's side of a turn its code ran that stopped: why, in the
        conversation. An agent's run is kept with it already (`forward`).
        """
        if self.host is None or self.turns <= turns_before:
            return
        # An answer its agent was giving is not in the conversation yet.
        self.keep_stopped(stopped, cut_answer([], cut=False))

    def keep_stopped(self, stopped: Stopped, said: Sequence[Any] = ()) -> KeptTurn:
        """Keep the turn that stopped in the conversation: what may be kept of
        it (`what_is_kept`), ``said`` being what its agent said and did that
        the conversation has not. Saved as the turn ends.
        """
        messages = self.history.messages
        at = _last_asked_index(messages)
        at = len(messages) if at < 0 else at
        kept = what_is_kept(stopped, [*messages[at:], *said], messages[:at])
        self._hold(kept.messages)
        return kept

    def _hold(self, messages: List[Any]) -> None:
        """Take a conversation some messages of which are replaced, the ones
        they replace let go of: what the store has of them too.
        """
        held = {id(message) for message in messages}
        self._originals = {
            key: kept for key, kept in self._originals.items() if key in held
        }
        self.history.messages = messages
        self._unsaved = True

    async def leave_out(self, texts: Sequence[str]) -> None:
        """Leave out of the conversation the messages a check of this agent
        stopped where they were copied; one whose turn runs is checked in it.
        """
        if self.turn != "idle":
            return
        stopped = Stopped("", texts=tuple(texts))
        self._hold(what_is_kept(stopped, earlier=self.history.messages).earlier)
        await self._sync()

    def _unsaid(self, message_id: str) -> None:
        """A message taken away from the conversation."""
        self.history.messages = [
            message
            for message in self.history.messages
            if _id_of(message) != message_id
        ]
        self._unsaved = True

    def answers_to(self, caller: Caller) -> bool:
        """Whether a caller may drive this session: who opened it, or the machine itself.

        A session a host opened (Slack, Discord) is its linked person's: they
        open it on the web, signed in as themselves, from the host's *Open in
        Datalayer* — never another person, nor another host's
        installation.
        """
        if caller.kind == "local":
            return True
        if self.opened_by.kind == "host" and caller.kind == "person":
            return bool(caller.uid) and caller.uid == self.opened_by.uid
        # An embed's visitors are one owner's token each: told apart by the
        # visit their token was issued for.
        return (caller.kind, caller.uid, caller.visit) == (
            self.opened_by.kind,
            self.opened_by.uid,
            self.opened_by.visit,
        )

    def joined_by(self, caller: Caller, *, shared: bool = False) -> None:
        """Say a person who did not open the session joined it, as the route
        found them (`routes.agentspecs._may_drive`): the agent's owner, who
        then presses in it on the ui socket as its opener does; or, with
        ``shared``, somebody it is shared with, who reads it and posts in
        it and answers only what a turn of their own asks. Its store scope
        stays its opener's.

        Parameters
        ----------
        caller : Caller
            Who joined, a person.
        shared : bool
            True for somebody it is shared with; false for the agent's owner.
        """
        if not _may_join(caller) or (caller.kind == "channel" and not shared):
            return
        if shared:
            self._joiners.discard(caller.uid)
            self._guests.add(caller.uid)
        else:
            self._guests.discard(caller.uid)
            self._joiners.add(caller.uid)

    def left_by(self, caller: Caller) -> None:
        """Say a person joins the session no more: it is shared with them no
        longer, or they own its agent no longer.

        Parameters
        ----------
        caller : Caller
            Who it was.
        """
        if _may_join(caller):
            self._joiners.discard(caller.uid)
            self._guests.discard(caller.uid)

    def shared_with(self, caller: Caller) -> bool:
        """Whether a caller joined the session as somebody it is shared with
        (`joined_by`, shared): neither its opener nor the agent's owner.

        Parameters
        ----------
        caller : Caller
            Who asks.

        Returns
        -------
        bool
            True for a guest of the session.
        """
        return (
            _may_join(caller)
            and caller.uid in self._guests
            and not self.answers_to(caller)
        )

    def turn_posted_by(self, caller: Caller) -> bool:
        """Whether a person posted the turn under way, or the last one.

        Parameters
        ----------
        caller : Caller
            Who asks.

        Returns
        -------
        bool
            True when the turn is theirs.
        """
        return _may_join(caller) and caller.uid == self._turn_poster_uid

    def may_answer(self, caller: Optional[Caller]) -> bool:
        """Whether a caller answers what the turn under way waits on — a
        question, an approval, a step-up: its opener, the agent's owner who
        joined it, and whoever posted the turn that asks. Somebody the
        session is shared with never answers what another person's turn asks.

        Parameters
        ----------
        caller : Caller or None
            Who answers; ``None`` for a request that names nobody (the
            session's own).

        Returns
        -------
        bool
            True when the answer is theirs to give.
        """
        if caller is None or self.answers_to(caller):
            return True
        if not _may_join(caller):
            return False
        return caller.uid in self._joiners or self.turn_posted_by(caller)

    def _answered_by_whom_may(self) -> None:
        """Refuse an answer from somebody who may not give it (`may_answer`),
        and any that came through a client: what a turn waits on, an approval
        among them, is its person's to answer in Datalayer (`sessions.asked`).
        """
        poster = _REQUEST_POSTER.get()
        if poster is not None and poster.through:
            from agent_runtimes.sessions.asked import ANSWERED_IN_DATALAYER

            raise SessionRefused(
                409,
                ANSWERED_IN_DATALAYER.format(
                    waits=self._waiting_for()
                    if self._question is not None
                    else "This session waits for its person."
                ),
            )
        if not self.may_answer(_REQUEST_POSTER.get()):
            raise SessionRefused(403, NOT_YOURS_TO_ANSWER)

    def keep_opener_token(self, caller: Caller, bearer: str) -> None:
        """Keep the token of a request its opener made, for its memory.

        A session's memory is its opener's, whoever posts a turn of it
        (`memory_token`): the token of the opener's latest request is kept,
        so that a turn the agent's owner posts after joining remembers in
        the opener's memories, never the owner's.

        Parameters
        ----------
        caller : Caller
            The request's authorized caller: kept only when it is the
            session's opener, a person.
        bearer : str
            The request's token, ``""`` for none.
        """
        if caller.through:
            # A question through a client holds no sign-in of the person's.
            return
        if bearer and caller.kind == "person" and self.answers_to(caller):
            self._opener_token = bearer

    def memory_token(self, bearer: str) -> str:
        """The token the turn under way remembers with: its opener's own.

        Memory written during a session's turns belongs to its opener,
        whoever posts the turn (`agents.memory.remember_for`): the opener's
        turn remembers with its own token, kept for later; a turn the
        agent's owner posts after joining remembers with the opener's kept
        token — ``""`` when the opener made no request since this runtime
        held the session, and the turn then remembers nothing, said so. A
        turn somebody the session is shared with posts remembers nothing and
        recalls nothing (`agents.memory.Withheld`).

        Parameters
        ----------
        bearer : str
            The token of the request that posts the turn.

        Returns
        -------
        str
            The opener's token for the turn's memory.
        """
        from agent_runtimes.agents.memory import SHARED_TURN, Withheld

        poster = _REQUEST_POSTER.get()
        if poster is None:
            # A request that names no poster: the session's own (its opener's).
            return bearer
        if poster.through:
            # Its own token remembers nothing: the opener's, when one is held.
            return self._opener_token
        if self.answers_to(poster):
            self.keep_opener_token(poster, bearer)
            return bearer
        if self.shared_with(poster) or poster.kind == "channel":
            # Somebody it is shared with, or a place it declared: nothing of
            # the opener's memory is read or written for their turn, with
            # the opener's token or uid.
            return Withheld(SHARED_TURN)
        return self._opener_token

    def pressed_by(self, caller: Caller) -> bool:
        """Whether a caller presses in this session: who drives it
        (`answers_to`), or the agent's owner who joined it (`joined_by`);
        somebody it is shared with, only what a turn of their own waits on.

        Parameters
        ----------
        caller : Caller
            Who pressed.

        Returns
        -------
        bool
            True when the press is theirs to make.
        """
        if self.answers_to(caller):
            return True
        if not _may_join(caller):
            return False
        if caller.uid in self._joiners:
            return True
        return (
            caller.uid in self._guests
            and self.turn == "waiting"
            and self.turn_posted_by(caller)
        )

    # --- streaming -----------------------------------------------------------------

    def _emit(self, chunk: str) -> None:
        """Stream an encoded event, when a request reads the turn."""
        if self._queue is not None:
            self._queue.put_nowait(chunk)

    def emit(self, event: Any) -> None:
        """Stream an AG-UI event to whoever reads the turn now."""
        self._emit(_encode(event))

    def _end_stream(self) -> None:
        """End what the request reading the turn streams."""
        if self._queue is not None:
            self._queue.put_nowait(None)
            self._queue = None

    def _platform_event(self, kind: str, *, bearer: str = "", **fields: Any) -> None:
        """Send one event of this session to the platform, fire-and-forget
        (`sessions.events.emit`), for the deployment it is of. Nothing is
        sent for a session a team's turn started that the platform has no
        object of (`sessions.platform.off_the_platform`): ai-agents would
        answer each one that it is nobody's.
        """
        from agent_runtimes.sessions.platform import off_the_platform

        if off_the_platform(self):
            return
        session_events.emit(
            self.address,
            kind,
            bearer=bearer,
            deployment_uid=self.deployment_uid,
            **fields,
        )

    def session_event(self) -> str:
        """The ``agent.session`` event: what the session is now."""
        from ag_ui.core import CustomEvent

        return _encode(CustomEvent(name="agent.session", value=self.describe()))

    def _open_stream(self, run_id: str = "") -> asyncio.Queue[Optional[str]]:
        """A stream for the next request, under a run id."""
        queue: asyncio.Queue[Optional[str]] = asyncio.Queue()
        self._queue = queue
        self._run_id = run_id or _new_id()
        self._goes_on = False
        return queue

    def turn_goes_on(self) -> None:
        """Let the turn just started go on when the request that reads it closes.

        Asked by who posts a turn and may not stay to read it (a command that
        posts one line, a channel whose request times out): the turn runs to
        its end, or to what it waits for, its messages kept and told to
        everybody in the session as any turn's are (`tell_said`). It is
        stopped as a session is (``POST …/stop``). Never for a visitor's
        session: a visitor gone stops what they asked for, which nobody else
        pays to finish.
        """
        if self.opened_by.kind != "visitor":
            self._goes_on = True

    async def _drain(
        self, queue: asyncio.Queue[Optional[str]], head: str = ""
    ) -> AsyncIterator[str]:
        """What a request streams: the turn's events, until it ends or waits.

        A client gone before either stops the turn: what it asked for is not
        wanted any more. The session stays open. A turn its poster asked to
        go on (`turn_goes_on`) is left running with nobody reading it.
        """
        ended = False
        try:
            if head:
                yield head
            while True:
                chunk = await queue.get()
                if chunk is None:
                    ended = True
                    return
                yield chunk
        finally:
            if not ended and self._queue is queue and self._task is not None:
                if self._goes_on:
                    # Nobody reads it: its events are dropped, its messages
                    # kept and told at its end.
                    self._queue = None
                else:
                    self._task.cancel()

    def _may_be_acted_in(self) -> None:
        """Refuse what is done in a session that is paused or ended, or being paused."""
        if self._pausing:
            raise SessionRefused(
                409, f"Session {self.uid} is being paused: resume it to go on."
            )
        if self.state == "paused":
            raise SessionRefused(
                409, f"Session {self.uid} is paused: resume it before going on."
            )
        if self.state == "ended":
            raise SessionRefused(
                409,
                f"Session {self.uid} ended; an ended session is not resumed — clone it to go on from it.",
            )

    def _may_go_on(self) -> None:
        """Refuse a turn of a session that is paused or ended, being paused,
        or whose turn runs.
        """
        self._may_be_acted_in()
        if self.turn in ("running", "waiting"):
            raise SessionBusy(
                f"Session {self.uid} is "
                + ("answering" if self.turn == "running" else "waiting for an answer")
                + ": wait, or stop it.",
            )

    def _enter_turn(
        self,
        author: Any,
        remembering: str,
        token: str,
        *,
        woken_by: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Enter the session in the context under way: its record, who posts,
        whose memory, what the conversation switched, a visitor's limits.

        What a turn's task does first (`_start_turn`), and what a person does
        in the session outside a turn (`acted_in`): both are decided as the
        session's, by the same rules.
        """
        from agent_runtimes.agents.callers import is_host_visitor
        from agent_runtimes.agents.memory import remember_for
        from agent_runtimes.agents.switches import enter_conversation_switches
        from agent_runtimes.agents.visitors import (
            enter_battle_run,
            enter_visitor_run,
            use_turn_token,
        )

        host_visitor = is_host_visitor(self.opened_by)
        visitor = self.opened_by.kind == "visitor" and not host_visitor
        enter_posting(author)
        # Every turn runs in its session, the first and each one after:
        # what reads the run's session — its memory above all — has it,
        # an agent with no record of its own in its run too. The turn that
        # opens a session a trigger woke says so here: this is where the
        # session's record begins.
        self.recorder.start(self.uid, woken_by=woken_by, facts=self.facts())
        # It remembers for whoever opened the session, each person apart,
        # a visitor not signed in nothing — a turn the agent's owner posts
        # after joining in the opener's memories, with the opener's token.
        remember_for(self.opened_by, remembering)
        # What this conversation switched, for its turn alone: never the
        # agent's, which every conversation with it shares.
        enter_conversation_switches(self.agent_id, self.switches)
        # A visitor's turn is marked as one, and reads only; its models
        # are called as the deployment's principal, its owner paying.
        use_turn_token(token if visitor else "")
        # A visitor's turn of a catalogue Battle reaches its books with
        # the Battle's key, its token naming the Battle.
        enter_battle_run(self.opened_by.battle if visitor else "")
        # An embed's visitor is nobody the platform knows: their turn
        # only reads, and asks nobody, as a visitor's.
        if self.opened_by.kind == "embed":
            enter_visitor_run(f"embed:{self.opened_by.visit}")
        # A host's visitor too: only reading, an approval refused
        # in the visitor's sentence rather than addressed to anybody.
        if host_visitor:
            enter_visitor_run(f"host:{self.opened_by.visit}:{self.opened_by.uid}")

    async def acted_in(self, work: Callable[[], Awaitable[Any]]) -> Any:
        """What a person does in the session outside a turn, done as the
        session's: an MCP App's tool call (`mcp.apps`).

        ``work`` runs in a task of its own with the session entered
        (`_enter_turn`), so what decides a tool call of a turn decides it the
        same way. No turn is taken and nothing is streamed: a session that is
        answering is acted in too. Refused in a session that is paused, ended
        or being paused.
        """
        self._may_be_acted_in()
        # The caller's token, set by the route, as a turn reads it.
        token = get_request_user_jwt() or ""
        remembering = self.memory_token(token)
        author = author_of(request_poster(self))

        async def entered() -> Any:
            self._enter_turn(author, remembering, token)
            return await work()

        return await asyncio.get_running_loop().create_task(entered())

    def _start_turn(
        self,
        work: Callable[[], Awaitable[None]],
        *,
        run_id: str = "",
        wraps_run: bool,
        head: str = "",
        counts: bool = True,
        takes_turn: bool = True,
        woken_by: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[str]:
        """Run ``work`` as the session's turn, and stream it.

        ``wraps_run``: the turn is framed by ``RUN_STARTED`` and ``RUN_FINISHED``
        here — the code's turns; an agent's run frames its own. ``counts``: it
        is one of a visitor's turns — opening with nothing to
        say is not. ``takes_turn``: false for a run that only carries what the
        page's tools answered, part of the turn under way (`page_tools`): the
        session's minutes are checked, and no turn is taken.
        """
        from ag_ui.core import RunErrorEvent, RunFinishedEvent, RunStartedEvent

        from agent_runtimes.agents.callers import is_host_visitor

        self._may_go_on()
        # A host's visitor is capped at ai-agents' exchange, and their
        # turn calls the models as the deployment's principal, as a
        # visitor's at its address does.
        host_visitor = is_host_visitor(self.opened_by)
        visitor = self.opened_by.kind == "visitor" and not host_visitor
        if visitor and counts:
            from agent_runtimes.agents.visitors import admit_turn

            refusal = admit_turn(
                self.opened_by.uid,
                self.started_at,
                take=takes_turn,
                unlimited=self.opened_by.turns_unlimited,
            )
            if refusal:
                raise SessionRefused(429, refusal)
        queue = self._open_stream(run_id)
        self.turn = "running"
        # The caller's token, set by the route: what they allow is read with it.
        token = get_request_user_jwt() or ""
        # Its memory is its opener's, whoever posts the turn.
        remembering = self.memory_token(token)
        turns_before = self.turns
        # Who posted it: the person's messages of the turn are theirs.
        author = author_of(request_poster(self))
        self._turn_poster_uid = str(request_poster(self).uid or "")
        # Who is in the session now: its poster, from where they posted.
        self.seen_posting(author)
        # What the conversation said before it: the rest is told as it ends.
        before = self.said_ids()

        async def runner() -> None:
            """The turn, framed, its failure said on the stream."""
            self._enter_turn(author, remembering, token, woken_by=woken_by)
            cancelled = False
            failed = ""
            try:
                if wraps_run:
                    self.emit(RunStartedEvent(thread_id=self.uid, run_id=self._run_id))
                await work()
                if wraps_run:
                    self.emit(RunFinishedEvent(thread_id=self.uid, run_id=self._run_id))
            except asyncio.CancelledError:
                cancelled = True
                raise
            except (SessionRefused, InvalidAnswer) as refused:
                failed = redact(str(refused))
                self._say_why_it_stopped(Stopped(failed), turns_before)
                self.emit(RunErrorEvent(message=failed))
            except GuardrailBlockedError as blocked:
                # A call its code's agent made, refused and not done; or what
                # it was asked, or answered, stopped by a check.
                stopped = stopped_of(blocked)
                failed = stopped.sentence
                self._say_why_it_stopped(stopped, turns_before)
                code = REFUSED if stopped.kind == REFUSED else None
                self.emit(RunErrorEvent(message=failed, code=code))
            except Exception as error:  # noqa: BLE001 - said on the stream
                # Said, and logged, with any credential in it withheld.
                logger.error(
                    "A turn of session %s failed: %s",
                    self.uid,
                    redact("".join(traceback.format_exception(error))),
                )
                failed = f"The turn failed: {redact(str(error))}"
                self._say_why_it_stopped(Stopped(failed), turns_before)
                self.emit(RunErrorEvent(message=failed))
            finally:
                self._question = None
                self._answer = None
                self._asked = None
                self.turn = "idle"
                if not cancelled:
                    # The stream ends once the turn is in the store: a
                    # scheduler stopping the runtime as it ends loses
                    # nothing.
                    await self.recorder.settled(self.uid)
                    try:
                        await self._sync()
                    except SessionRefused as refused:
                        logger.warning(
                            "Session %s was not brought up to date: %s",
                            self.uid,
                            refused.reason,
                        )
                    # What the platform is told of the turn (`sessions.events`).
                    self._told_of_turn(failed, turns_before, token)
                    # What everybody connected reads of it (`tell_said`).
                    self.tell_said(before, author)
                # Whatever became of the turn — a spoken one is cancelled
                # when the person speaks over it — the next is its opener's
                # way again, never this one's.
                self._turn_via = ""
                self._end_stream()

        self._task = asyncio.get_running_loop().create_task(runner())
        return self._drain(queue, head)

    def _told_of_turn(self, failed: str, turns_before: int, bearer: str) -> None:
        """`_turn_events`, never failing the turn it tells of: what goes
        wrong telling the platform, or counting, is said in the log and left.
        """
        try:
            self._turn_events(failed, turns_before, bearer)
        except Exception as error:  # noqa: BLE001 - telling never fails a turn
            logger.warning(
                "Session %s: the platform was not told of its turn: %s",
                self.uid,
                error,
            )

    def _turn_events(self, failed: str, turns_before: int, bearer: str) -> None:
        """The events of a turn that ended: ``run.failed`` with the sentence,
        else ``run.finished`` and, when the person had a turn, ``turn.completed``
        with its number, the usage so far and the name; both say which way
        the turn came (``via``, `sessions.events.VIAS`).

        A session nobody's account holds (a visitor's, an embed's visitor's)
        has no object of the Operator's, which ai-agents would take its events
        for: its turn is counted with the minute's instead (`sessions.traffic`),
        the first of its conversation said so, and nothing of what was said.
        """
        from agent_runtimes.sessions.traffic import (
            VISITOR,
            count_turn,
            nobodys,
            via_of_caller,
        )

        via = self._turn_via or via_of_caller(self.opened_by)
        self._turn_via = ""
        if self.turn == "waiting":
            # The run ended on a question: `ask` said so.
            return
        if nobodys(self.opened_by):
            if failed:
                count_turn(via, VISITOR, failed=True)
            elif self.turns > turns_before:
                count_turn(via, VISITOR, opened=turns_before == 0)
            return
        if failed:
            self._platform_event(
                "run.failed",
                bearer=bearer,
                error=failed,
                run=self._run_id,
                via=via,
            )
            return
        self._platform_event(
            "run.finished",
            bearer=bearer,
            run=self._run_id,
        )
        if self.turns > turns_before:
            self._platform_event(
                "turn.completed",
                bearer=bearer,
                turn=self.turns,
                usage=dict(self.info.usage),
                via=via,
                **({"name": self.name} if self.name else {}),
            )

    # --- the code's channel --------------------------------------------------------

    async def deliver(self, event: Event) -> None:
        """What the agent's code shows, as AG-UI events (the `Channel`)."""
        from ag_ui.core import (
            CustomEvent,
            StepFinishedEvent,
            StepStartedEvent,
            TextMessageContentEvent,
            TextMessageEndEvent,
            TextMessageStartEvent,
        )

        if isinstance(event, Delta):
            if event.message_id not in self._streamed:
                self._streamed[event.message_id] = []
                self.emit(
                    TextMessageStartEvent(message_id=event.message_id, role="assistant")
                )
            self._streamed[event.message_id].append(event.text)
            if event.text:
                self.emit(
                    TextMessageContentEvent(
                        message_id=event.message_id, delta=event.text
                    )
                )
        elif isinstance(event, Message):
            # A message delivered again under its id is that message changed:
            # it is written again whole, under the same id, which a page
            # draws in place of what it said.
            if self._streamed.pop(event.id, None) is None:
                self.emit(TextMessageStartEvent(message_id=event.id, role="assistant"))
                if event.text:
                    self.emit(
                        TextMessageContentEvent(message_id=event.id, delta=event.text)
                    )
            self.emit(TextMessageEndEvent(message_id=event.id))
            shows: Optional[Dict[str, Any]] = None
            if event.components:
                # What it shows: a display under the message, its buttons
                # offered with the tokens this session minted.
                shown = self._answer_shows(
                    _shows_id(event.id),
                    event.id,
                    event.author,
                    event.components,
                    event.data,
                )
                self.show_op(ShowOp(scope=self.uid, id=shown.id, body=shown))
                shows = shown.model_dump(mode="json")
                # And on the run's record, as the answer is.
                self.recorder.start(self.uid)
                self.recorder.shown(
                    event.id, event.author, event.components, event.data
                )
            if event.author != self.app.name:
                # Who said it, a fact about the message.
                self.show_op(
                    MetaOp(scope=self.uid, id=event.id, body={"author": event.author})
                )
            if self._said is not None:
                self._said[event.id] = event.text
            self._said_by_agent(
                event.id,
                event.text,
                name=event.author if event.author != self.app.name else "",
                shows=shows,
            )
        elif isinstance(event, Removed):
            self._unsaid(event.message_id)
            # The message goes, and what it showed with it.
            self.show_op(RemoveOp(scope=self.uid, id=event.message_id))
        elif isinstance(event, StepDelta):
            # A step's output as it comes: its output so far
            # patched in — any credential in it withheld — which the
            # chat draws in place.
            running = self._steps.get(event.step_id)
            if running is None:
                raise ValueError(f"Step {event.step_id} is not running.")
            running = replace(running, output=(running.output or "") + event.text)
            self._steps[event.step_id] = running
            output = StepShown.of(shown_step(running)).output
            self.show_op(
                PatchOp(
                    scope=self.uid,
                    id=event.step_id,
                    body=[{"op": "replace", "path": "/data/output", "value": output}],
                )
            )
        elif isinstance(event, Step):
            if event.ended_at is None:
                self._steps[event.id] = event
                self.emit(StepStartedEvent(step_name=event.name))
            else:
                self._steps.pop(event.id, None)
                self.emit(StepFinishedEvent(step_name=event.name))
            # AG-UI's step is its name: what the chat shows of it — its
            # kind, the step it is nested in, its input, output or error —
            # is its display beside it.
            shown = StepShown.of(event).wire()
            self.show_op(ShowOp(scope=self.uid, id=shown.id, body=shown))
        elif isinstance(event, Shown):
            # A side panel or a page of its own, opened or changed.
            self._elements[event.id] = event
            self.show_op(self._element_op(event))
        elif isinstance(event, WindowMessage):
            # For the page the agent sits in, not the conversation.
            self.show_op(
                WindowOp(
                    scope=self.uid,
                    body=WindowBody(name=WINDOW_MESSAGE, args={"data": event.data}),
                )
            )
        elif isinstance(event, Said):
            # A line said aloud: the page says and captions
            # it as it does an agent's `voice.say`.
            self.emit(
                CustomEvent(
                    name=VOICE_SAY_EVENT,
                    value={
                        "text": event.text,
                        "voice": event.voice,
                        "language": event.language,
                    },
                )
            )
        elif isinstance(event, Interrupted):
            # The person spoke over the agent: a client playing its voice stops it.
            self.emit(CustomEvent(name=VOICE_INTERRUPTED_EVENT, value={}))
        elif isinstance(event, PageShown):
            # A widget's page, shown in place for its inputs.
            self.emit(
                CustomEvent(
                    name=AGENT_PAGE,
                    value={"inputs": event.inputs, "outputs": event.outputs},
                )
            )
        elif isinstance(event, Closed):
            self._elements.pop(event.element_id, None)
            self.show_op(RemoveOp(scope=self.uid, id=event.element_id))

    def show_op(self, op: UiOp) -> None:
        """Say a ``reactor.ui`` op to the page: on the session's ui socket,
        numbered and kept for a resume (RU-W). The run stream
        carries the conversation's text only.
        """
        UI_HUB.emit(op)

    def said_ids(self) -> Set[str]:
        """The ids of the messages the conversation says now, as
        `thread_of` says them: what a turn's end does not tell again.

        Returns
        -------
        set of str
            The AG-UI ids of its messages.
        """
        return {str(said.get("id") or "") for said in thread_of(self.messages)}

    def presence_role(self, caller: Caller) -> str:
        """The role a caller is present with in the session
        (`sessions.presence`): ``owner`` for the agent's owner — the machine
        itself, an owner who joined it, the account the agent runs as —
        ``collaborator`` for anybody else (somebody it is shared with, a
        person's own session of another account's agent, a channel's
        writer). The ui socket says an opener's role from the platform's own
        owner check; this is what a post with no socket is said as.

        Parameters
        ----------
        caller : Caller
            Who is present.

        Returns
        -------
        str
            ``owner`` or ``collaborator``.
        """
        from agent_runtimes.agents.callers import runtime_owner_uid
        from agent_runtimes.agents.principal import deployment_of, owner_of
        from agent_runtimes.sessions.presence import COLLABORATOR, OWNER

        if caller.kind == "local":
            return OWNER
        if caller.kind != "person" or not caller.uid:
            return COLLABORATOR
        if caller.uid in self._joiners:
            return OWNER
        if caller.uid in self._guests:
            return COLLABORATOR
        deployment = deployment_of(self.instance)
        owner = owner_of(deployment) if deployment else runtime_owner_uid()
        return OWNER if owner and owner == caller.uid else COLLABORATOR

    def seen_posting(self, author: Optional[Dict[str, Any]]) -> None:
        """Say the poster of the turn starting is in the session
        (`sessions.presence.SessionPresence.posted`), from the channel their
        request said (`set_request_channel`) or their channel token's place.
        A caller stamped no author (a visitor, an embed, a host) is nobody
        presence names. Never fails the turn.
        """
        if not author:
            return
        from agent_runtimes.sessions.presence import channel_of_author

        try:
            poster = request_poster(self)
            PRESENCE.posted(
                self.uid,
                author,
                PRESENCE.role_of(self.uid, str(author.get("uid") or ""))
                or self.presence_role(poster),
                channel_of_author(author, _REQUEST_CHANNEL.get()),
            )
        except Exception as error:  # noqa: BLE001 - presence never fails a turn
            logger.warning(
                "Session %s: its poster's presence was not said: %s",
                self.uid,
                redact(str(error)),
            )

    def tell_said(self, before: Set[str], author: Optional[Dict[str, Any]]) -> None:
        """Tell everybody connected to the session each message a turn added:
        a ``meta`` op on its ui socket per message not in ``before``, its
        body ``{said: <the message as thread_of says it>, by: <the uid of
        the turn's poster>}``. The run stream reaches only who posted the
        turn; the others — its opener, the agent's owner who joined it —
        read the person's message, its author with it, and the agent's
        answer here. Who posted it has them already from the run, and
        leaves the turn ``by`` them.

        Never fails the turn it tells of: what goes wrong is logged.

        Parameters
        ----------
        before : set of str
            The ids said before the turn (`said_ids`).
        author : dict or None
            The turn's poster (`sessions.authors.author_of`); ``None`` for
            a caller stamped none (``by`` is then ``""``).
        """
        by = str((author or {}).get("uid") or "")
        try:
            for said in thread_of(self.messages):
                message_id = str(said.get("id") or "")
                if not message_id or message_id in before:
                    continue
                self.show_op(
                    MetaOp(
                        scope=self.uid,
                        id=message_id,
                        body={SAID_KEY: said, "by": by},
                    )
                )
        except Exception as error:  # noqa: BLE001 - telling never fails a turn
            logger.warning(
                "Session %s: what its turn said was not told: %s",
                self.uid,
                redact(str(error)),
            )

    # --- what its answers offer -----------------------------------

    def _actions(self) -> ActionRegistry:
        """The actions of its code, each pressable only where a display offered it.

        Minted with a secret of this session's: a token says this session,
        this display and this action, and nothing else.
        """
        if self._ui_actions is None:
            if self.host is None:
                raise RuntimeError(
                    f"{self.app.name} has no code here: nothing offers an action."
                )
            registry = ActionRegistry(secrets.token_bytes(32))
            # Each typed by the model its code declares.
            for name, model in self.host.app.action_payloads.items():
                registry.register(name, model, self._run_pressed, plugin=self.app.id)
            # What answers what its code asks: taken by the
            # run that names the press, never dispatched.
            registry.register(
                ANSWER_ACTION, Answer, self._never_dispatched, plugin=self.app.id
            )
            self._ui_actions = registry
        return self._ui_actions

    async def _never_dispatched(self, payload: Answer, context: Any) -> None:
        """An answer is the waiting question's, taken by `_answered`."""
        raise RuntimeError("An answer is taken by the run that names it.")

    async def _run_pressed(self, payload: BaseModel, context: Any) -> None:
        """A press the registry let through, its payload its model: the code's
        `@app.action`.
        """
        assert self.session is not None
        await self.host.press(self.session, context.action, payload)

    def offered(self) -> List[Dict[str, Any]]:
        """What the session offers of its code's actions: each
        action its agent spec declares, on the agent's own display, with
        the token this session minted — what a page's block or a client of
        the session API presses. None for an agent without code.
        """
        if self.host is None:
            return []
        registry = self._actions()
        return [
            {
                "display_id": AGENT_DISPLAY,
                **registry.offer(self.uid, AGENT_DISPLAY, name).model_dump(
                    exclude_none=True
                ),
            }
            for name in self.host.app.actions
        ]

    def check_press(self, press: UiAction) -> UiAction:
        """A press checked before anything runs: offered
        to this session on that display (403), an action its code declares
        (422), with what it takes (422, each field and why). An answer is
        checked against its question when the run takes it.
        """
        from agent_runtimes.agents.application import action_payload

        if self.host is None:
            raise UnknownUiAction(
                f"{self.app.name} has no code here: it offers nothing to press."
            )
        registry = self._actions()
        registry.authorize(self.opened_by, self.uid, press)
        if press.action != ANSWER_ACTION:
            try:
                action_payload(
                    press.action,
                    self.host.app.action_payloads[press.action],
                    press.payload,
                )
            except ValueError as wrong:
                raise UiActionPayloadInvalid(str(wrong)) from None
        return press

    def _answer_shows(
        self,
        display_id: str,
        message_id: str,
        title: str,
        nodes: Any,
        data: Optional[Mapping[str, Any]],
        where: str = "inline",
    ) -> Any:
        """What an answer or an element shows, as its display, its buttons offered.

        A button pressing an action its code has none of is refused here, as
        the answer is sent: never a button that does nothing, or a message.
        """
        shown = AnswerShows.of(display_id, message_id, title, nodes, data, where)
        names = answer_actions(nodes)
        if names:
            registry = self._actions()
            missing = [name for name in names if name not in registry.names()]
            if missing:
                raise ValueError(
                    f"{self.app.name} shows a button for {', '.join(missing)}, "
                    "which it has no @app.action for."
                )
            shown.actions = [
                registry.offer(self.uid, display_id, name) for name in names
            ]
        return shown.wire()

    def _element_op(self, shown: Shown) -> ShowOp:
        """An element opened or changed: its display, where it shows said in it."""
        display = self._answer_shows(
            shown.id, shown.id, shown.title, shown.components, shown.data, shown.where
        )
        return ShowOp(scope=self.uid, id=display.id, body=display)

    def press_up(self, caller: Caller, press: UiAction) -> Dict[str, str]:
        """A press of something a display offered, come up the ui socket
        (RU-W): checked — offered to this session, on that display
        (403 not offered, 422 unknown) — and kept for the run that runs it,
        which names it (``forwardedProps.agent.press``). Nothing runs here.
        """
        if not self.pressed_by(caller):
            raise UiActionRefused(f"Session {self.uid} is not yours to press in.")
        self.check_press(press)
        key = press.idempotency_id or secrets.token_urlsafe(12)
        if key not in self._presses and len(self._presses) >= MAX_PRESSES:
            raise UiActionBusy(
                f"{len(self._presses)} presses wait for their run: run one first."
            )
        self._presses[key] = press.model_copy(update={"idempotency_id": key})
        return {"press": key}

    def _take_press(self, key: Any) -> UiAction:
        """The press a run names, checked on the socket; once."""
        press = self._presses.pop(str(key), None) if isinstance(key, str) else None
        if press is None:
            raise SessionRefused(
                422,
                f"No press {key!r} waits here: press it again "
                "(a press goes up the ui socket first).",
            )
        return press

    async def ask(self, session_id: str, question: Question) -> Any:
        """What the code asks: a file already given answers a file; else the person is asked.

        The stream ends on the question, and the turn waits for the answer.
        """
        from ag_ui.core import RunFinishedEvent

        if isinstance(question, FileQuestion) and self._unasked:
            return self._unasked.pop(0)
        self._question = question
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._answer = future
        # Asked in words in the conversation, and as a display under those
        # words that answers it: its choices as buttons, its
        # fields as a form, each press of it the answer.
        said = Message(_new_id(), self.uid, question_in_words(question), self.app.name)
        await self.deliver(said)
        asked = QuestionShown.of(f"{said.id}-ask", said.id, question)
        asked.actions = [self._actions().offer(self.uid, asked.id, ANSWER_ACTION)]
        self._asked = asked
        self.show_op(AskOp(scope=self.uid, id=asked.id, body=asked.wire()))
        # The run ends on the question, and says so in its result: what a
        # reader with no page — a schedule, a test — reads as waiting.
        self.emit(
            RunFinishedEvent(
                thread_id=self.uid,
                run_id=self._run_id,
                result={"asking": question_of(question)},
            )
        )
        self.turn = "waiting"
        # Its record says it waits, and the platform is told: whoever opened
        # it sees it needs their answer.
        self.recorder.start(self.uid)
        self.recorder.asked(self.uid, question_of(question).get("kind", ""))
        self._platform_event(
            "question.asked",
            bearer=get_request_user_jwt() or "",
            question=question_of(question),
            run=self._run_id,
        )
        self._waiting_turns_told()
        self._end_stream()
        return await future

    def _waiting_turns_told(self) -> None:
        """The person's messages so far, counted on the platform's record as
        its code waits for an answer: the turn is not over, and only its end
        says ``turn.completed`` (one request); a listing in between says them.
        Nothing for a session nobody's account holds.
        """
        from agent_runtimes.sessions.platform import report
        from agent_runtimes.sessions.traffic import nobodys

        if self.turns and not nobodys(self.opened_by):
            report(self, get_request_user_jwt() or "", turns=self.turns)

    def _go_on(
        self, answer: Any, *, run_id: str = "", head: str = ""
    ) -> AsyncIterator[str]:
        """Answer the question waited on, and stream the rest of the turn."""
        from ag_ui.core import RunStartedEvent

        future = self._answer
        assert future is not None
        question = self._question
        asked = self._asked
        if asked is not None and question is not None:
            # Answered: it says by what, and offers nothing any more.
            self.show_op(
                PatchOp(
                    scope=self.uid,
                    id=asked.id,
                    body=[
                        {
                            "op": "replace",
                            "path": "/data/answered",
                            "value": answer_in_words(question, answer),
                        },
                        {"op": "replace", "path": "/actions", "value": []},
                    ],
                )
            )
        self._asked = None
        queue = self._open_stream(run_id)
        self.turn = "running"
        self._question = None
        self._answer = None
        self.emit(RunStartedEvent(thread_id=self.uid, run_id=self._run_id))
        if question is not None:
            self._platform_event(
                "question.answered",
                bearer=get_request_user_jwt() or "",
                question=question_of(question),
                run=self._run_id,
            )
        future.set_result(answer)
        return self._drain(queue, head)

    def _waiting_for(self) -> str:
        """What the session waits for, in a sentence."""
        question = self._question
        assert question is not None
        return (
            f"{self.app.name} is waiting for an answer: {question_in_words(question)}"
        )

    # --- the lifecycle -------------------------------------------------------------

    async def _open_code(self, woken_by: Optional[Dict[str, Any]] = None) -> None:
        """The record begins, and the code's ``start`` runs."""
        await run_hooks("open", self, {"agent": self.agent_spec, "woken_by": woken_by})
        self.recorder.start(self.uid, woken_by=woken_by, facts=self.facts())
        await self.recorder.flush(self.uid)
        if self.host is not None and self.session is None:
            self.session = await self.host.open(
                opened_by=self.user_id,
                settings=self.settings,
                uid=self.uid,
                modes=self.modes,
                profile=self.profile or None,
            )
            # Its code's session is with a profile from now on: the first,
            # when none was said.
            self.profile = self.session.profile or ""

    def open(
        self,
        *,
        opener: str = "",
        woken_by: Optional[Dict[str, Any]] = None,
        head: str = "",
        bearer: str = "",
    ) -> AsyncIterator[str]:
        """Start: the session's record begins, the code's ``start`` runs, then the opener.

        A session a schedule woke runs, in the opener's place, the
        handler its code declared for that schedule, when it declared one: the
        trigger's prompt is what its agent is asked otherwise.
        """
        try:
            schedule = self._woken_schedule(woken_by)
        except SessionRefused:
            _SESSIONS.pop(self.uid, None)
            raise

        async def work() -> None:
            """The turn."""
            said_first = self.host is not None and schedule is None and bool(opener)
            if said_first:
                # Said before its code's ``start`` runs: what that start asks,
                # and its answers, come after the person's first words.
                self._said_by_person(opener)
            await self._open_code(woken_by)
            if schedule is not None:
                await self._scheduled_code(schedule, opener)
                return
            if not opener:
                return
            if said_first:
                await self._code_message(opener)
                return
            words = self._settings_in_words()
            said = f"{opener}\n\n{words}" if words else opener
            await self._run_agent(self._with_turn(said), bearer=bearer)

        return self._start_turn(
            # A silent open (nothing to say) runs no agent, so it frames its own empty run:
            # a client reading the stream sees it end, not cut short.
            work,
            wraps_run=self.host is not None or not opener,
            head=head,
            counts=bool(opener),
            woken_by=woken_by,
        )

    async def _scheduled_code(self, name: str, opener: str) -> None:
        """Run the handler its code declared for a schedule, recorded as a run.

        No agent's run frames it, so nothing else records it: it
        is kept as the agent's runs are, and as a framework's turn is — the
        run begun, the turn (what woke it, what its code said), its output,
        or how it stopped — and its steps, as its code's steps always are.
        """
        assert self.host is not None and self.session is not None
        recorder = self.recorder
        recorder.start(self.uid)
        recorder.ran(self.uid)
        asked = opener.strip() or f"Woken by its schedule {name}."
        self._said = {}
        try:
            await self.host.tick(name, session=self.session)
        except BaseException as error:
            said = str(error) or type(error).__name__
            recorder.start(self.uid)
            recorder.ended(
                "stopped",
                f"Stopped: {cut(said, 300)}",
                {"error": type(error).__name__, "schedule": name},
            )
            await recorder.flush(self.uid)
            raise
        finally:
            said_by_code = self._said or {}
            self._said = None
        answer = "\n\n".join(text for text in said_by_code.values() if text)
        recorder.start(self.uid)
        if recorder.kept("turn"):
            recorder.turned(asked, answer)
        recorder.ended(
            "answered", cut(answer, 300), {"length": len(answer), "schedule": name}
        )
        await recorder.flush(self.uid)

    def _woken_schedule(self, woken_by: Optional[Mapping[str, Any]]) -> Optional[str]:
        """The schedule of its code a tick woke it for, by the trigger's position
        among the agent's triggers; ``None`` when no schedule
        woke it, it has no code, or its code declared no schedule there.

        Refused when the tick names no position, or when the trigger the
        running agent spec has there is not the schedule the code declared:
        its code and its agent spec are of different versions.
        """
        if self.host is None or not woken_by or woken_by.get("kind") != "schedule":
            return None
        position = woken_by.get("position")
        if not isinstance(position, int) or isinstance(position, bool):
            raise SessionRefused(
                422, "The schedule that woke the session names no trigger position."
            )
        name = self.host.app.schedule_at(position)
        if name is None:
            return None
        triggers = self.app.triggers
        trigger = triggers[position] if position < len(triggers) else None
        cron = self.host.app._schedule_crons.get(name, "")
        if trigger is None or trigger.type != "schedule" or trigger.cron != cron:
            raise SessionRefused(
                409,
                f"The trigger at {position} of {self.app.name} is not the schedule "
                f"{name} ({cron}) its code declares: its code and its agent spec differ.",
            )
        return name

    def _with_turn(
        self, text: str, parts: Sequence[Mapping[str, Any]] = ()
    ) -> List[Dict[str, Any]]:
        """The person's next message — and the files a model is given whole
        with it — as the AG-UI run's messages: the new turn alone, the
        conversation before it being the store's.
        """
        content: Any = (
            [{"type": "text", "text": text}, *[dict(part) for part in parts]]
            if parts
            else text
        )
        return [{"id": _new_id(), "role": "user", "content": content}]

    async def _message_code(self, text: str) -> None:
        """A message, for the code: its ``message``, or its agent's answer."""
        if self.session is None:
            await self._open_code()
        self._said_by_person(text)
        await self._code_message(text)

    async def _code_message(self, text: str) -> None:
        """What its code does with a message the person said (`_said_by_person`)."""
        assert self.session is not None
        session = self.session
        said = self.history.messages[-1] if self.history.messages else None
        if (
            said is not None
            and asks(said)
            and await self._for_others(text, _id_of(said))
        ):
            # For other agents alone: its code is not given it, and it is
            # kept in the conversation quoted, as every model is to read it.
            _kept_for_others(said, text)
            self._unsaved = True
            self._say_for_others(_id_of(said))
            return
        spoken = heard_input()
        if spoken is not None and self.host.app.handler("audio") is not None:
            # Said on the page and heard there — in the browser or by
            # Datalayer's speech service — its code's ``@app.audio`` is given
            # what was heard; the sound stayed where it was heard.
            speech = HeardSpeech(
                text=text,
                language=spoken.language,
                engine=spoken.engine,
                where=spoken.where,
            )
            await self._code_turn(text, lambda: self.host.heard(session, speech))
            return
        await self._code_turn(text, lambda: self.host.message(session, text))

    async def _code_turn(self, asked: str, work: Callable[[], Awaitable[Any]]) -> None:
        """Run what its code does with a person's message, kept as a turn:
        what they asked and what its code said.

        The agent its code runs keeps its own turn as its run ends (the
        record's capability), and then none is added here; a code that
        answers by itself — ``session.send`` with no model — is kept here,
        so that its threads count their turns and are found by the words
        asked.
        """
        recorder = self.recorder
        before = recorder.turns_of(self.uid)
        self._said = {}
        try:
            await work()
            said = self._said or {}
        finally:
            self._said = None
        # The agent's run keeps its turn in a task of its own once its stream
        # ends: waited for, so that the turn is not kept twice.
        await recorder.settled(self.uid)
        if recorder.turns_of(self.uid) != before:
            return
        recorder.start(self.uid)
        if recorder.kept("turn"):
            recorder.turned(asked, "\n\n".join(text for text in said.values() if text))

    async def _files_code(self, text: str, given: List[UploadedFile]) -> None:
        """Give the code files sent without being asked: its
        ``file``, given them and the words; without one, the words go to its
        ``message`` and the files wait for what it asks.
        """
        self._keep(given)
        if self.host.app.handler("file") is None:
            self._unasked.extend(given)
        if self.session is None:
            await self._open_code()
        assert self.session is not None
        names = ", ".join(file.name for file in given)
        said = text.strip()
        self._said_by_person(f"{said}\n\n(Sent {names}.)" if said else f"Sent {names}.")
        session = self.session
        await self._code_turn(
            f"{said}\n\n(Sent {names}.)" if said else f"Sent {names}.",
            lambda: self.host.files(session, given, said),
        )

    async def _press_code(self, press: UiAction, given: List[UploadedFile]) -> None:
        """A press of what was offered, for the code: its `@app.action`, run
        through the registry that offered it, which
        answers a retry of the same press once.

        The files given with it answer what the code asks for a file, now or
        later in the session.
        """
        self._keep(given)
        self._unasked.extend(given)
        if self.session is None:
            await self._open_code()
        await self._actions().dispatch(self.opened_by, self.uid, press)

    async def _page_code(self, inputs: Mapping[str, Any]) -> None:
        """Run its page on its inputs."""
        if self.session is None:
            await self._open_code()
        assert self.session is not None
        await self.host.page(self.session, inputs)

    def _answered(
        self, press: UiAction, *, run_id: str = "", head: str = ""
    ) -> AsyncIterator[str]:
        """The question waiting, answered by a press of what it offered
        (``reactor.answer``): checked against what was asked
        before the code goes on; the person's words are the conversation's.
        """
        question, asked = self._question, self._asked
        if self.turn != "waiting" or question is None or asked is None:
            raise SessionRefused(409, f"{self.app.name} asks nothing now.")
        self._answered_by_whom_may()
        if press.display_id != asked.id:
            raise SessionRefused(409, "That question is no longer asked.")
        given = Answer.model_validate(press.payload).value
        if isinstance(question, FileQuestion):
            # A file is answered by the ref its upload answered: read back for whoever uploaded it, here.
            [given] = given_files(
                [given], scope=self.uid, owner=owner_of(self.opened_by)
            )
        try:
            value = _checked(question, given)
        except (InvalidAnswer, ValueError) as wrong:
            raise SessionRefused(422, str(wrong)) from None
        if isinstance(question, FileQuestion):
            self._keep([value])
        if isinstance(question, (TextQuestion, ChoiceQuestion)):
            self._answer_said(str(value))
        return self._go_on(value, run_id=run_id, head=head)

    def _answer_waiting(
        self,
        *,
        text: str = "",
        values: Optional[Mapping[str, Any]] = None,
        run_id: str = "",
        head: str = "",
    ) -> AsyncIterator[str]:
        """Answer what the code waits on with what came, or say what it waits for."""
        self._answered_by_whom_may()
        question = self._question
        if isinstance(question, FormQuestion) and values is not None:
            return self._go_on(dict(values), run_id=run_id, head=head)
        if isinstance(question, (TextQuestion, ChoiceQuestion)) and text:
            self._answer_said(text)
            return self._go_on(text, run_id=run_id, head=head)
        raise SessionRefused(409, self._waiting_for())

    def _answer_said(self, text: str) -> None:
        """An answer to what its code asks, in the conversation, stamped
        with whoever answered: the request answering is not the turn's task,
        where its poster was entered (`_start_turn`).
        """
        with posting_as(author_of(request_poster(self))):
            self._said_by_person(text)

    def message(
        self, text: str, *, bearer: str = "", head: str = ""
    ) -> AsyncIterator[str]:
        """A message: an answer to what the code asks, else the next turn."""
        text = text.strip()
        if not text:
            raise SessionRefused(422, "Nothing to send: write a message first.")
        if self.turn == "waiting":
            return self._answer_waiting(text=text, head=head)
        if self.host is not None:
            return self._start_turn(
                lambda: self._message_code(text), wraps_run=True, head=head
            )

        async def work() -> None:
            """The turn."""
            words = self._settings_in_words()
            said = f"{text}\n\n{words}" if words else text
            await self._run_agent(self._with_turn(said), bearer=bearer)

        return self._start_turn(work, wraps_run=False, head=head)

    def pressed(
        self,
        press: UiAction,
        *,
        files: Optional[List[UploadedFile]] = None,
        run_id: str = "",
        head: str = "",
    ) -> AsyncIterator[str]:
        """A press, checked (`check_press`), run as a turn: an answer to the
        question waiting (``reactor.answer``), else the `@app.action` it
        pressed with its typed payload. Nothing pressed is
        ever said to the model.

        Files given with it are the session's: they answer what the code asks
        for a file.
        """
        if press.action == ANSWER_ACTION:
            return self._answered(press, run_id=run_id, head=head)
        poster = _REQUEST_POSTER.get()
        if poster is not None and self.shared_with(poster):
            # Somebody it is shared with answers what a turn of their own
            # asks, and presses nothing else of it.
            raise SessionRefused(403, NOT_YOURS_TO_ANSWER)
        if self.turn == "waiting":
            raise SessionRefused(409, self._waiting_for())
        given = list(files or [])
        refused = given_refused(self.app, given)
        if refused:
            raise SessionRefused(422, refused)
        return self._start_turn(
            lambda: self._press_code(press, given),
            run_id=run_id,
            wraps_run=True,
            head=head,
        )

    def run_page(
        self, inputs: Mapping[str, Any], *, head: str = ""
    ) -> AsyncIterator[str]:
        """Run its page on its inputs: checked against its form
        first — refused with the sentence — then its ``@app.page``, its
        outputs a ``agent.page`` event. Not a turn of the conversation.
        """
        if self.host is None or self.host.app.handler("page") is None:
            raise SessionRefused(
                422,
                f"{self.app.name} has no page of its code (@app.page) here: nothing runs it.",
            )
        if self.turn == "waiting":
            raise SessionRefused(409, self._waiting_for())
        try:
            page_values(self.app, inputs)
        except ValueError as wrong:
            raise SessionRefused(422, str(wrong)) from None
        return self._start_turn(
            lambda: self._page_code(inputs), wraps_run=True, head=head
        )

    def _keep(self, given: List[UploadedFile], path: str = "") -> None:
        """Say the files given among the session's, and on the record:
        name, type, size, digest and place — never the bytes.
        """
        for file in given:
            digest = "sha256:" + hashlib.sha256(file.content).hexdigest()
            self.files.append(
                {
                    "name": file.name,
                    "type": file.media_type,
                    "size": len(file.content),
                    "path": path,
                    "digest": digest,
                }
            )
            self.recorder.start(self.uid, facts=self.facts())
            self.recorder.filed(
                self.uid,
                name=file.name,
                media_type=file.media_type,
                size=len(file.content),
                digest=digest,
                path=path,
            )

    def _files_for_agent(
        self, given: List[UploadedFile]
    ) -> Tuple[str, List[Mapping[str, Any]]]:
        """What the agent is told of the files given — where they are, or their
        text — and those its model is given whole.

        With a shell, every file is put in its sandbox. Without one, a text
        file goes in the message; an image, a recording or a PDF goes to the
        model as it is; anything else is refused.
        """
        shell = bool(self.app.permissions.computer.shell)
        words: List[str] = []
        whole: List[Mapping[str, Any]] = []
        for file in given:
            if shell:
                path = put_in_sandbox(self.agent_id, self.uid, file)
                words.append(placed_in_words(file, path))
                self._keep([file], path)
            elif not is_text(file) and seen_whole(file.media_type):
                whole.append(
                    media_part(
                        file.media_type,
                        base64.b64encode(file.content).decode("ascii"),
                    )
                )
                words.append(f"The file {file.name} ({file.media_type}) is attached.")
                self._keep([file])
            else:
                words.append(text_in_words(file))
                self._keep([file])
        return "\n\n".join(words), whole

    def _choose_profile(self, chosen: Any) -> None:
        """The profile a run names: taken when none was said yet,
        kept after — a conversation keeps the profile it started with.
        """
        if chosen is None or chosen == "":
            return
        if not isinstance(chosen, str):
            raise SessionRefused(422, "The profile sent is not a profile's id.")
        try:
            profile = profile_choice(self.app, chosen)
        except ValueError as wrong:
            raise SessionRefused(422, str(wrong)) from None
        assert profile is not None
        if self.profile and self.profile != profile.id:
            now = profile_choice(self.app, self.profile)
            raise SessionRefused(
                409,
                f"This conversation is with {now.label if now else self.profile}: "
                f"start another to talk to {profile.label}.",
            )
        self.profile = profile.id

    async def _settings_then(
        self, changed: Mapping[str, Any], work: Callable[[], Awaitable[None]]
    ) -> None:
        """The settings the page changed, told to its code first (``settings``),
        then the turn.
        """
        if changed:
            if self.session is None:
                await self._open_code()
            assert self.session is not None
            await self.host.settings(self.session, changed)
        await work()

    def change_settings(
        self, values: Mapping[str, Any], *, head: str = ""
    ) -> AsyncIterator[str]:
        """A settings change: checked against its form's schema, kept, its code's ``settings`` run.

        A form the code is waiting on — its fields are the settings — is answered by it.
        """
        try:
            updated = form_values(
                self.app.interface.settings, {**self.settings, **values}
            )
        except InvalidAnswer as wrong:
            raise SessionRefused(422, str(wrong)) from None
        if self.turn == "waiting":
            answered = self._answer_waiting(values=values, head=head)
            self.settings = updated
            return answered
        self.settings = updated

        async def work() -> None:
            """The turn."""
            if self.host is not None:
                if self.session is None:
                    await self._open_code()
                assert self.session is not None
                await self.host.settings(self.session, values)

        return self._start_turn(work, wraps_run=True, head=head)

    def _settings_in_words(self) -> str:
        """The settings, in words, when they changed since they were last sent."""
        if self.settings == self._sent_settings:
            return ""
        self._sent_settings = dict(self.settings)
        return "\n".join(
            f"{field_title(self.app.interface.settings, key)}: {value}"
            for key, value in self.settings.items()
            if str(value).strip()
        )

    def window_message(self, data: Any, *, head: str = "") -> AsyncIterator[str]:
        """A message from the page the agent sits in: its
        code's ``window`` runs on it, as a turn, streamed — what it sends back
        with ``session.send_window_message`` a ``agent.window`` event.

        Refused for an agent whose code reads none: a spec, or code
        without ``@app.window``.
        """
        if self.host is None or self.host.app.handler("window") is None:
            raise SessionRefused(
                422,
                f"{self.app.name} reads no window message: its code has no @app.window.",
            )
        try:
            json.dumps(data)
        except (TypeError, ValueError):
            raise SessionRefused(422, "A window message is what JSON writes.") from None

        async def work() -> None:
            """The turn."""
            if self.session is None:
                await self._open_code()
            assert self.session is not None
            await self.host.window(self.session, data)

        return self._start_turn(work, wraps_run=True, head=head)

    def audio(
        self,
        chunks: Any,
        *,
        content_type: str,
        language: str = "",
        bearer: str = "",
        head: str = "",
    ) -> AsyncIterator[str]:
        """The person spoke: a turn's sound, in the chunks it came in,
        heard once it has all come, then the turn — its code's ``@app.audio`` with
        what was heard, or, without one, the words as the person's message,
        marked spoken. Heard on this machine when it can, else by Datalayer's
        speech service with the caller's token. What could not be heard is
        said in a sentence on the stream; nothing heard is kept.
        """
        from agent_runtimes.agents.speech import hear_speech
        from agent_runtimes.voice import hear
        from agent_runtimes.voice.protocol_audio import AudioNotHeard

        if self.turn == "waiting":
            raise SessionRefused(
                409,
                self._waiting_for() + " Answer it in words: it is not heard.",
            )

        async def work() -> None:
            """The turn: heard, then answered."""
            # Spoken: what the platform is told of it says so (`_turn_events`).
            self._turn_via = "voice"
            if self.host is not None:
                if self.session is None:
                    await self._open_code()
                assert self.session is not None
                session = self.session
                try:
                    await self.host.audio(
                        session,
                        chunks,
                        content_type=content_type,
                        language=language,
                        token=bearer or None,
                    )
                except AudioNotHeard as refused:
                    raise SessionRefused(422, str(refused)) from None
                return
            try:
                heard = await hear_speech(
                    chunks,
                    content_type=content_type,
                    language=language,
                    token=bearer or None,
                )
            except AudioNotHeard as refused:
                raise SessionRefused(422, str(refused)) from None
            # For the record, the turn was said.
            spoken = heard.spoken()
            hear(spoken)
            words = self._settings_in_words()
            said = f"{heard.text}\n\n{words}" if words else heard.text
            await self._run_agent(
                self._with_turn(said),
                bearer=bearer,
                forwarded={"voice": spoken.as_payload()},
            )

        return self._start_turn(work, wraps_run=self.host is not None, head=head)

    async def interrupt(self) -> None:
        """The person spoke over the agent: the client reading
        the turn is told (``voice.interrupted``) before its stream ends, what
        runs is cancelled, and its code's ``@app.interrupted`` runs. The
        session stays open for what the person says next — unlike Stop,
        nothing waits to be resumed.
        """
        from ag_ui.core import CustomEvent

        if self.state == "paused":
            raise SessionRefused(
                409, f"Session {self.uid} is paused: resume it before going on."
            )
        self.emit(CustomEvent(name=VOICE_INTERRUPTED_EVENT, value={}))
        await self._close()
        self.turn = "idle"
        if self.host is not None and self.session is not None:
            # Nothing left to cancel; told to the code, and to the ui socket.
            await self.host.interrupt(self.session)

    async def stop(self) -> None:
        """Stop: what runs is cancelled, the code's ``stop`` runs, and the
        session is ``paused`` — in the record too — until resumed.
        A question waited on is cancelled, and said.
        """
        if self.state == "paused":
            raise SessionRefused(409, f"Session {self.uid} is paused already.")
        if self.state == "ended":
            raise SessionRefused(
                409, f"Session {self.uid} ended; an ended session is not stopped."
            )
        if self._pausing:
            raise SessionRefused(409, f"Session {self.uid} is being paused.")
        cancelled = {"turn": self.turn == "running", "question": self.turn == "waiting"}
        # From here to ``paused`` it takes no turn (`_may_go_on`) and no
        # second pause: giving its memory the conversation takes its time.
        self._pausing = True
        try:
            await self._close()
            await self._sync()
            # What the conversation holds is given to its agent's memory
            # first, when it has one: a session resumed, or a new one, has it.
            self.remembered = await self._remember()
            self.state = "paused"
            self.turn = "idle"
        finally:
            self._pausing = False
        self.recorder.start(self.uid, facts=self.facts())
        self.recorder.paused(self.uid, cancelled=cancelled, remembered=self.remembered)
        if self.host is not None and self.session is not None:
            # Its own `stop` has nothing left to cancel: it runs, and what it
            # shows is kept in the conversation for whoever resumes it.
            await self.host.stop(self.session)
        # Paused in the store: a listing says so, a resume finds it.
        await self._sync()

    async def _remember(self) -> Dict[str, Any]:
        """Give the turns of the conversation not given yet to its agent's
        memory, as the session is paused: ``{saved: <messages given>, turns:
        <turns given so far>}``, ``{}`` for an agent without memory, and
        ``refused: <why>`` beside them when its memory refuses — said, and the session paused all the same
        (its record is what a resume reads). Nothing of a conversation
        nobody signed in for.
        """
        from agent_runtimes.agents.memory import remember_for, withheld
        from agent_runtimes.memory import get_memory_backend

        backend = get_memory_backend(self.agent_id)
        if backend is None:
            return {}
        remember_for(self.opened_by, self.memory_token(get_request_user_jwt() or ""))
        why = withheld()
        if why:
            return {"saved": 0, "turns": self.remembered_turns, "refused": why}
        turns = [
            turn for turn in _spoken_turns(self.history.messages) if turn["content"]
        ]
        asked = [i for i, turn in enumerate(turns) if turn["role"] == "user"]
        fresh = (
            turns[asked[self.remembered_turns] :]
            if len(asked) > self.remembered_turns
            else []
        )
        if not fresh:
            return {"saved": 0, "turns": self.remembered_turns}
        try:
            await backend.add(
                fresh, metadata={"session": self.uid, "on": "pause"}, session=self.uid
            )
        except Exception as error:  # noqa: BLE001 - said; the session is paused all the same
            logger.warning(
                "Session %s: its memory took nothing on pause: %s",
                self.uid,
                redact(str(error)),
            )
            return {
                "saved": 0,
                "turns": self.remembered_turns,
                "refused": cut(str(error), 300),
            }
        self.remembered_turns = len(asked)
        return {"saved": len(fresh), "turns": self.remembered_turns}

    async def end(self) -> Dict[str, Any]:
        """End: what runs is cancelled, the code's ``end`` runs, the runtime
        no longer holds the session and the store no longer keeps it. Its
        conversation is answered, exported, to whoever ended it: nothing of
        the session stays anywhere else.
        """
        await run_hooks("end", self, {"by": "end"})
        await self._close()
        if self.host is not None and self.session is not None:
            # Nobody reads what it shows: the conversation is closed.
            await self.host.end(self.session)
        return await self._ended(by="end")

    async def logout(self) -> Dict[str, Any]:
        """The person signed out: the code's ``logout`` runs, then the session ends."""
        await self._close()
        if self.host is not None and self.session is not None:
            await self.host.logout(self.session)
        return await self._ended(by="logout")

    async def _ended(self, *, by: str) -> Dict[str, Any]:
        """The session ended: said in the record, deleted from the store (its
        export answered), and let go of.
        """
        await self._sync()
        self.turn = "idle"
        self.recorder.start(self.uid, facts=self.facts())
        self.recorder.session_ended(self.uid, by=by)
        await self.recorder.settled(self.uid)
        try:
            exported = await self.sessions.delete(self.uid)
        except SessionsRefused as refused:
            if refused.status != 404:
                raise SessionRefused(refused.status, refused.reason) from None
            exported = {
                "address": self.address,
                "agent_uid": self.agent_uid,
                "session_uid": self.uid,
                "details": {},
                "revision": None,
                "messages": [],
                "usage": {},
            }
        _SESSIONS.pop(self.uid, None)
        UI_HUB.forget(self.uid)
        UI_FILES.discard(self.uid)
        _forget_rules(self.uid)
        await self._forget_use()
        _forget_attached(self.uid)
        self.recorder.forget(self.uid)
        return exported

    async def _forget_use(self) -> None:
        """What it used of its limits goes with it, and the harness's session that did it."""
        from agent_runtimes.guardrails.session_use import session_uses

        shield = self._shield()
        if shield is not None:
            await shield.forget_session(self.uid)
        session_uses().forget(self.uid)

    async def _close(self) -> None:
        """Cancel the turn and the question waited on, and end the stream.
        A turn a protocol's own adapter runs (`chat_turn`) is cancelled and
        waited for as the session's own is: nothing of it runs on — a model
        call, a tool — once the session is stopped, interrupted or ended.
        """
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        for turn in list(self._chat_runs.values()):
            await turn.stop()
        if self._answer is not None and not self._answer.done():
            self._answer.cancel()
        self._question = None
        self._answer = None
        self._asked = None
        self._end_stream()

    def resume(self, *, head: str = "") -> AsyncIterator[str]:
        """Resume: the conversation so far, then the code's ``resume``; open again."""
        from ag_ui.core import MessagesSnapshotEvent

        if self.state != "paused":
            raise SessionRefused(409, f"Session {self.uid} is open, not paused.")
        self.state = "open"
        self.turn = "idle"

        async def work() -> None:
            """The turn."""
            self.emit(MessagesSnapshotEvent(messages=_snapshot(self.history.messages)))
            # What its messages showed, and what was open beside the
            # conversation, shown again on the socket (RU-W).
            for message in self.history.messages:
                display = (getattr(message, "metadata", None) or {}).get("shows")
                if display:
                    self.show_op(ShowOp(scope=self.uid, id=display["id"], body=display))
            for shown in self._elements.values():
                self.show_op(self._element_op(shown))
            await self._opened_again()

        return self._start_turn(work, wraps_run=True, head=head)

    async def _opened_again(self) -> None:
        """What opens a paused session again on this runtime, whoever asks:
        the ``resume`` hooks, a ``session`` entry with ``state: open`` and
        ``runs_on`` rewritten (whether or not this runtime wrote its first),
        the store told it is open here, then the code's ``resume``.
        """
        await run_hooks(
            "resume", self, {"held": not self.resumed, "runs_on": self.runs_on}
        )
        self.recorder.forget_started(self.uid)
        self.recorder.start(self.uid, resumed=True, facts=self.facts())
        await self.recorder.flush(self.uid)
        # Open in the store again.
        await self._sync()
        if self.host is not None:
            state = dict(self.session.state) if self.session is not None else {}
            self.session = await self.host.resume(
                self.uid,
                state,
                opened_by=self.user_id,
                settings=self.settings,
                elements=list(self._elements.values()),
            )

    async def resume_with_nobody_there(self) -> None:
        """Resume with nobody there to read it: the Operator gave the
        runtime its conversations back (a runtime's resume), and each session
        that was open is open again, held by this runtime, where it runs said
        again (``runs_on``).

        What `resume` does but its stream: no conversation is replayed to a
        client, no turn is taken, nobody is said to be in the session. A
        resume that fails lets the session go: kept in its store, held by
        nobody, for its person to resume themselves.

        Raises
        ------
        SessionRefused
            409 for a session that is open; a hook's refusal; what the store
            refused.
        """
        if self.state != "paused":
            raise SessionRefused(409, f"Session {self.uid} is open, not paused.")
        self.state = "open"
        self.turn = "idle"
        try:
            await self._opened_again()
            await self.recorder.settled(self.uid)
        except BaseException:
            self.state = "paused"
            _SESSIONS.pop(self.uid, None)
            _forget_rules(self.uid)
            self.recorder.forget(self.uid)
            raise

    # --- an agent's run -----------------------------------------------------------

    async def _run_agent(
        self,
        history: List[Dict[str, Any]],
        *,
        bearer: str,
        forwarded: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """A run of the agent it extends, through its own AG-UI app,
        streamed; ``forwarded`` its ``forwardedProps`` — how the message was
        heard when it was said.
        """
        body = {
            "threadId": self.uid,
            "runId": self._run_id,
            "state": None,
            "messages": history,
            "tools": [],
            "context": [],
            "forwardedProps": dict(forwarded) if forwarded else None,
        }
        await self.forward(body, bearer=bearer)

    async def _said_with_files(
        self, messages: List[Dict[str, Any]], text: str, files: List[UploadedFile]
    ) -> List[Dict[str, Any]]:
        """The conversation with the files given in its last message: what the
        agent is told of them after the words, and what its model is given
        whole beside them (`_files_for_agent`). The messages as they came
        when no file was given.
        """
        if not files or not messages:
            return messages
        words, parts = await asyncio.to_thread(self._files_for_agent, files)
        content: Any = f"{text}\n\n{words}" if words else text
        if parts:
            # What its model is given whole: an image, a recording, a PDF.
            content = [{"type": "text", "text": content}, *parts]
        return [*messages[:-1], {**messages[-1], "content": content}]

    async def _agent_turn(
        self,
        asked: str,
        body: Dict[str, Any],
        bearer: str,
        *,
        told: str = "",
        files: Optional[List[UploadedFile]] = None,
    ) -> None:
        """A turn of an agent run as such: the run is its agent's, as the
        chat sent it, and the session keeps the turn — what was asked and
        what it answered — since its agent was made with no record of an
        agent. ``told`` is what the chat's title bar says for this run;
        ``files`` those given with it, in its last message
        (`_said_with_files`).
        """
        forwarded = body.get("forwardedProps")
        if isinstance(forwarded, Mapping):
            forwarded = {
                key: value for key, value in forwarded.items() if key != "agent"
            }
        said = await self._said_with_files(
            [dict(m) for m in body.get("messages") or [] if isinstance(m, Mapping)],
            asked,
            list(files or []),
        )
        self.recorder.start(self.uid, facts=self.facts())
        run = {
            "state": None,
            "tools": [],
            "context": [],
            **body,
            "threadId": self.uid,
            "runId": self._run_id,
            "messages": said,
            "forwardedProps": forwarded or None,
        }
        said_back = await self.forward(run, bearer=bearer, instructions=told)
        # A message for other agents alone is no turn of this agent's.
        if said_back is not None:
            # Kept at once, with nothing awaited first: a prompt that
            # has its answer stops reading — which cancels the turn —
            # and may stop its runtime with it. A turn cut before its
            # answer leaves none.
            self.recorder.start(self.uid, facts=self.facts())
            self.recorder.turned(said_back.asked or asked, said_back.answered)
            self.recorder.keep(self.uid)

    # --- a chat over a protocol route ----------------------------------------------

    def chat_turn(self, asked: str, bearer: str) -> "ChatTurn":
        """A turn of the session run by a protocol's own adapter — a chat
        over Vercel AI, whose stream is not AG-UI's: the adapter is given the
        session's conversation (`ChatTurn.conversation`) and saves the run to
        it, and the session keeps the turn as it keeps any other — its
        name from the first one, its turns, usage and last activity, the
        record of an agent run as such, the events the platform is told.

        Raises
        ------
        SessionRefused
            409 for a session that is paused (the route resumes it first),
            ended, waits for an answer, or whose turn runs: two runs of one
            conversation would each act from the same history, and only one
            of them be kept.
        """
        if self.turn == "waiting":
            raise SessionRefused(409, self._waiting_for())
        self._may_go_on()
        self._turn_poster_uid = str(request_poster(self).uid or "")
        # Who is in the session now: its poster, from where they posted.
        self.seen_posting(author_of(request_poster(self)))
        turn = ChatTurn(
            live=self,
            asked=asked,
            bearer=bearer,
            turns_before=self.turns,
            run_id=_new_id(),
            author=author_of(request_poster(self)),
            remembering=self.memory_token(bearer),
            before=self.said_ids(),
        )
        self._chat_runs[turn.run_id] = turn
        self.turn = "running"
        self._run_id = turn.run_id
        return turn

    async def begin_with(self, earlier: Sequence[Any]) -> None:
        """A chat that comes with a past — its page reloaded under a new id,
        its runtime a new one — opens its session with it: the messages its
        client holds before the new turn are the session's conversation from
        the start, each read by the agent's checks with its first turn
        (`guardrails.common.imported`). Only a session with nothing said yet
        takes one: after that the store's conversation is the truth, and a
        client's copy of it is not read.
        """
        if self.turns or self.messages or not earlier:
            return
        try:
            conversation = await self.sessions.conversation(self.uid)
            conversation.messages.extend(imported(earlier))
            # The past a client holds is its poster's: never an author it says.
            with posting_as(author_of(request_poster(self))):
                self.info = await self.sessions.save(conversation)
            await self._reload()
        except SessionsRefused as refused:
            raise SessionRefused(refused.status, refused.reason) from None

    async def _chat_turn_ended(self, turn: "ChatTurn", failed: str) -> None:
        """What `_start_turn` does as a turn ends, for one a protocol's
        adapter ran: the conversation loaded again from the store, the name
        and the details written, the turn kept in the record of an agent run
        as such, the platform told. A turn the session's stop, interrupt or
        end cancelled (`ChatTurn.stop`) is only let go of, as a cancelled turn
        of the session's own is: what cancelled it brings the session up to
        date, and says what happened.
        """
        self._chat_runs.pop(turn.run_id, None)
        # The adapter saved the run to the store: `history` is stale.
        self._forwarded = True
        if turn.stopped:
            return
        if (
            not self._chat_runs
            and self.turn == "running"
            and (self._task is None or self._task.done())
        ):
            self.turn = "idle"
        try:
            await self._sync()
        except SessionRefused as refused:
            logger.warning(
                "Session %s was not brought up to date: %s", self.uid, refused.reason
            )
        if (
            self.turns > turn.turns_before
            and self.kind == "runtime-agent"
            and not turn.for_others
        ):
            # Its agent was made with no record of an agent: the session
            # keeps the turn, as `_agent_turn` does.
            answered = "\n\n".join(
                text
                for text in (
                    _words_of(message)
                    for message in self.history.messages[
                        _last_asked_index(self.history.messages) + 1 :
                    ]
                    if isinstance(message, ModelResponse)
                )
                if text
            )
            self.recorder.start(self.uid, facts=self.facts())
            asked = turn.kept.asked if turn.kept is not None else turn.asked
            self.recorder.turned(asked, answered)
            self.recorder.keep(self.uid)
        await self.recorder.settled(self.uid)
        self._run_id = turn.run_id
        self._told_of_turn(failed, turn.turns_before, turn.bearer)
        self.tell_said(turn.before, turn.author)

    def run_token(self, bearer: str) -> str:
        """The token a run of the session carries: the request's, but in a
        Preview a person opened theirs narrowed to the Spaces and
        the companies its agent is granted, held for it
        (`principal.ensure_preview_token`) — and without one the run is
        refused, never run with theirs.
        """
        person = str(self.acts_as.get("uid") or "")
        if self.acts_as.get("kind") != "person" or not person:
            return bearer
        if self.kind == "runtime-agent":
            # An agent run as such is no Preview: the person's own token, as
            # their agent always ran with.
            return bearer
        from agent_runtimes.agents.principal import (
            preview_grants,
            preview_token,
            preview_token_refusal,
        )

        agentspec_uid = str(self.instance.get("agentspec_uid") or "")
        grants = preview_grants(self.app)
        token = preview_token(agentspec_uid, person, grants)
        if token is None:
            raise SessionRefused(
                403, str(preview_token_refusal(agentspec_uid, person, grants))
            )
        return token

    async def _for_others(
        self,
        text: str,
        message_id: str,
        turn: Optional["asyncio.Task[Any]"] = None,
    ) -> bool:
        """Send a person's new message to the agents it names, and say whether
        it is for other agents alone: its own agent is then not run.

        The agents a message mentions answer it; the session's own agent
        answers one that mentions nobody, or that names it, alone or with
        others (`agent_runtimes.sessions.team_sends.addressed`). The one way
        a message is sent to them (`_send_to_named`), called by each way a turn
        runs before its agent is: an AG-UI run (`forward`, in the request's
        task: its ``turn``), a chat over a protocol's adapter
        (`ChatTurn.stream`), an agent written in Python (`_code_message`).

        A text with no name in it, or with its own agent's, is answered
        from the text alone. Any other reads the session's members, once,
        before its agent is run, and the send is handed what was read.
        When the members are not read, nobody is run: no model turn is
        spent on a message that names agents, and its poster alone is told
        what failed (`team_sends.addressed`).

        Once a message of the session named somebody, its own agent is told
        what it is typed as with each turn (`sessions.capability.tell_team`),
        from what was read anyway.

        Parameters
        ----------
        text : str
            What the person said.
        message_id : str
            The message's id in the conversation.
        turn : asyncio.Task, optional
            The task of a turn the session does not hold as its own.

        Returns
        -------
        bool
            True when the agents it names answer it and its own agent does not.
        """
        from agent_teams.mentions.envelope import own_agent_told

        from agent_runtimes.sessions.capability import tell_team
        from agent_runtimes.sessions.team_sends import OWN_AGENT, addressed

        try:
            read = await addressed(self, text, request_poster(self))
        except Exception as error:  # noqa: BLE001 - a mention never fails the turn
            logger.warning(
                "Session %s: who its message is for was not read: %s",
                self.uid,
                redact(str(error)),
            )
            read = OWN_AGENT
        # What its own agent is typed as, told to its model as an instruction
        # of this turn: read with who the message is for, nothing more.
        tell_team(own_agent_told(read.own))
        # A message with no id is sent to nobody: its own agent answers it.
        self._send_to_named(text, message_id, turn, read)
        return read.elsewhere and bool(message_id)

    def _say_for_others(self, message_id: str) -> None:
        """Say, in the run, that its message is for other agents alone
        (`agent_teams.mentions.contract.FOR_OTHERS_EVENT`): what reads the
        run knows its agent was not run, and waits for no answer of it.
        """
        from ag_ui.core import CustomEvent
        from agent_teams.mentions.contract import FOR_OTHERS_EVENT

        self.emit(CustomEvent(name=FOR_OTHERS_EVENT, value={"message_id": message_id}))

    def _send_to_named(
        self,
        text: str,
        message_id: str,
        turn: Optional["asyncio.Task[Any]"] = None,
        read: Any = None,
    ) -> None:
        """The members a person's new message names are asked beside the turn,
        through the team tools (`agent_runtimes.sessions.team_sends.send`):
        their answers are posted here once it is over. ``read`` is what
        `_for_others` read to say who the message is for: the members are
        not read again. Never fails, nor holds up, the turn.
        """
        from agent_runtimes.sessions.team_sends import send

        try:
            send(self, text, request_poster(self), message_id, turn=turn, read=read)
        except Exception as error:  # noqa: BLE001 - a mention never fails the turn
            logger.warning(
                "Session %s: its message was not sent to the agents it names: %s",
                self.uid,
                redact(str(error)),
            )

    async def forward(
        self, body: Dict[str, Any], *, bearer: str, instructions: str = ""
    ) -> Optional["_Said"]:
        """Run the agent on an AG-UI input, its events streamed: the session's
        conversation is held by the store for the run (the AG-UI adapter
        loads it, takes the client's new turn, and saves what the run added),
        so the run's messages are the new turn alone. What was asked and
        answered, in words, is returned — for the record of a turn — and `history` is
        loaded again as the turn ends.

        A person's new message that mentions only other agents is theirs to
        answer (`_for_others`): it is kept in the conversation, the run is
        framed with nothing in it, the agent is not run — no model is called
        — and ``None`` is returned: no turn of the agent's to record.

        ``instructions`` are told to the agent for this run besides its own —
        the modes the person is in: set by the runtime, never read
        from the request, whose system messages the agent does not take.

        A Preview's run carries the person's token narrowed to the Spaces its
        agent is granted, in place of theirs: every tool of
        the run reaches those Spaces and no other. Their own token is kept
        beside it for what the runtime does for them that is not a Space —
        reading the agent's documents (`record.own_token_for`).
        """
        from agent_runtimes.agents.record import persons_own_token
        from agent_runtimes.sessions.asked import told
        from agent_runtimes.transports.agui import run_conversation, run_instructions

        app = agui_app_of(self.agent_id)
        if app is None:
            raise SessionRefused(
                410, f"The agent of {self.app.name} is no longer on this runtime."
            )
        # The person's new message, when the run's last is theirs: a run
        # carrying what the page's tools answered names nobody.
        messages = body.get("messages") or []
        last = messages[-1] if messages else None
        asked, asked_id = "", ""
        if isinstance(last, Mapping) and last.get("role") == "user":
            asked, asked_id = _text_of(last.get("content")), str(last.get("id") or "")
            if await self._for_others(asked, asked_id, asyncio.current_task()):
                from ag_ui.core import RunFinishedEvent, RunStartedEvent

                # Kept as the adapter would have kept it, saved and told to
                # everybody as the turn ends (`_start_turn`).
                self._said_by_person(asked, asked_id, for_others=True)
                self.emit(RunStartedEvent(thread_id=self.uid, run_id=self._run_id))
                self._say_for_others(asked_id)
                self.emit(RunFinishedEvent(thread_id=self.uid, run_id=self._run_id))
                return None
        else:
            # Its turn goes on: its agent is told what the session holds it
            # is typed as, nothing read.
            from agent_teams.mentions.envelope import own_agent_told

            from agent_runtimes.sessions.capability import tell_team
            from agent_runtimes.sessions.team_sends import own_names

            tell_team(own_agent_told(own_names(self)))
        persons = bearer
        bearer = self.run_token(bearer)
        raw = json.dumps(body).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"accept", b"text/event-stream"),
        ]
        if bearer:
            headers.append((b"authorization", f"Bearer {bearer}".encode("latin-1")))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "root_path": "",
            "query_string": b"",
            "headers": headers,
            "client": ("127.0.0.1", 0),
            "server": ("agent-runtimes", 80),
        }
        delivered = False

        async def receive() -> Dict[str, Any]:
            """The run, once; then nothing until the run is done."""
            nonlocal delivered
            if delivered:
                await asyncio.Event().wait()
            delivered = True
            return {"type": "http.request", "body": raw, "more_body": False}

        status = 0
        refused: List[bytes] = []
        buffer = ""
        stopped_on = ""
        progress = Progress()

        async def send(message: Mapping[str, Any]) -> None:
            """Stream what the agent answers, and keep its text."""
            nonlocal status, buffer, stopped_on
            if message["type"] == "http.response.start":
                status = int(message["status"])
                return
            if message["type"] != "http.response.body":
                return
            chunk = bytes(message.get("body") or b"")
            if status >= 300:
                refused.append(chunk)
                return
            if not chunk:
                return
            text = chunk.decode("utf-8", errors="replace")
            events, buffer = _sse_events(buffer + text)
            for event in events:
                _follow(progress, event)
                if event.get("type") == "RUN_ERROR" and not stopped_on:
                    # Kept before it is told: a client that reads the run
                    # stopped may go, and the turn is in the session.
                    stopped_on = redact(str(event.get("message") or ""))
                    await turn.keep(stopped_on)
            self._emit(text)
            for event in events:
                # A call of a tool of the page: its answer, sent back, is
                # this turn's.
                self._page_calls.heard(event)
                if event.get("type") == "RUN_FINISHED":
                    turn.answered()

        def said() -> _Said:
            """What was asked and answered, in words: of a turn that stopped,
            what is kept of it.
            """
            if turn.kept is not None:
                return _Said(turn.kept.asked, turn.kept.answered)
            return _Said(asked, "\n\n".join(text for text, _ in progress.said()))

        # The adapter saves the run to the session's conversation: once it
        # has, `history` is stale until the turn ends and loads it again.
        self._forwarded = True
        with (
            run_instructions(
                "\n\n".join(
                    part
                    for part in (instructions, told(request_poster(self).through))
                    if part
                )
            ),
            run_conversation(self.sessions.store, self.scope),
            saving_elsewhere(),
            persons_own_token(persons if bearer != persons else None),
        ):
            # A client that has the whole answer stops reading, which cancels
            # the turn while its agent's run winds up: the store has the
            # answer once the run has saved it. A run that stops before its
            # answer is kept with why (`SessionsCapability.keeping`).
            async with self.sessions.keeping(
                self.uid, scope=self.scope, asked=asked, asked_id=asked_id
            ) as turn:
                turn.streamed = progress.messages
                await app(scope, receive, send)
                if status >= 300:
                    raise self._run_refused(status, refused)
        return said()

    @staticmethod
    def _run_refused(status: int, refused: Sequence[bytes]) -> SessionRefused:
        """What the agent's transport answered in place of a run, in its sentence."""
        said = b"".join(refused).decode("utf-8", errors="replace")
        # Its sentence, when it answered one (``{"detail": ...}``).
        try:
            detail = json.loads(said).get("detail")
        except (ValueError, AttributeError):
            detail = None
        if isinstance(detail, str) and detail:
            said = detail
        return SessionRefused(
            status, f"The agent refused the turn ({status}): {cut(said, 500)}"
        )

    def run_agui(
        self, body: Dict[str, Any], *, agent_props: Mapping[str, Any], bearer: str
    ) -> AsyncIterator[str]:
        """An AG-UI run of the session, as a chat sends it.

        ``forwardedProps.agent`` says what the page did besides the message: the
        settings it holds (``settings``), the option of each mode the person is
        in (``modes``), the option each drop-down of the chat's title bar is on
        (``header``, told to the agent for this run:
        :mod:`agent_runtimes.agents.header`), the files given (``files``), and a
        press checked on the ui socket (``press``, RU-W) — never an
        action of its own.

        The modes' instructions are told to the agent for this run, and the
        model one of them names is run on: through the code's ``session.agent``
        for an agent written in Python, else on the run itself.
        """
        # A model the run names is one its agent offers, or nothing runs:
        # refused before the turn starts, so the refusal is the answer's
        # status (`offered.run_model_refusal`); the agent's AG-UI app checks
        # it again.
        from agent_runtimes.models.offered import run_model_refusal

        # A visitor's run carries AG-UI's input, never the agent's switches.
        body = run_body_of(body, request_poster(self))
        not_offered = run_model_refusal(self.agent_id, body.get("model"))
        if not_offered:
            raise SessionRefused(400, not_offered)
        run_id = str(body.get("runId") or "")
        messages = [
            dict(m) for m in body.get("messages") or [] if isinstance(m, Mapping)
        ]
        last = messages[-1] if messages else {}
        text = _text_of(last.get("content")) if last.get("role") == "user" else ""
        settings = agent_props.get("settings")
        if settings is not None and not isinstance(settings, Mapping):
            raise SessionRefused(422, "The settings sent are not values by id.")
        self._choose_profile(agent_props.get("profile"))
        changed: Dict[str, Any] = {}
        if settings is not None:
            try:
                updated = form_values(
                    self.app.interface.settings, {**self.settings, **settings}
                )
            except InvalidAnswer as wrong:
                raise SessionRefused(422, str(wrong)) from None
            # What changed since the last run: its code is told.
            changed = {
                key: value
                for key, value in updated.items()
                if self.settings.get(key) != value
            }
            self.settings = updated
            # The page says them in its message: not said again.
            self._sent_settings = dict(self.settings)
        modes = agent_props.get("modes")
        if modes is not None and not isinstance(modes, Mapping):
            raise SessionRefused(422, "The modes sent are not options by mode id.")
        try:
            self.modes = mode_choice(self.app, {**self.modes, **(modes or {})})
        except ValueError as wrong:
            raise SessionRefused(422, str(wrong)) from None
        if self.session is not None:
            self.session._update_modes(self.modes)
        # What the chat's title bar says: its drop-downs, in the UI specs' words.
        try:
            header_told = header_instructions(agent_props.get("header"))
        except ValueError as wrong:
            raise SessionRefused(422, str(wrong)) from None
        files = given_files(
            agent_props.get("files"), scope=self.uid, owner=owner_of(self.opened_by)
        )
        if "action" in agent_props:
            # A page's block says a message, its files and its settings; a
            # button presses what was offered, up the ui socket.
            raise SessionRefused(
                422,
                "A run carries no action: a page's block sends a message, and a "
                "button presses what was offered up the ui socket, the run naming "
                "it with forwardedProps.agent.press.",
            )
        if "press" in agent_props:
            # Checked on the socket (RU-W): the run says which, and
            # nothing else.
            return self.pressed(
                self._take_press(agent_props.get("press")), files=files, run_id=run_id
            )
        if self.turn == "waiting":
            # The chat answers by pressing what the question offered — a file
            # by the ref its upload answered.
            raise SessionRefused(409, self._waiting_for())
        # Files given: what its agent spec takes, or its page's File upload asks for.
        refused = given_refused(self.app, files)
        if refused:
            raise SessionRefused(422, refused)
        if self.host is not None:
            if files:
                return self._start_turn(
                    lambda: self._settings_then(
                        changed, lambda: self._files_code(text, files)
                    ),
                    run_id=run_id,
                    wraps_run=True,
                )
            if not text:
                raise SessionRefused(422, "Nothing to send: write a message first.")
            return self._start_turn(
                lambda: self._settings_then(changed, lambda: self._message_code(text)),
                run_id=run_id,
                wraps_run=True,
            )
        if files and not text:
            raise SessionRefused(
                422, "A file was given with no message to run it with."
            )
        # A run that only carries what the page's tools answered, for the
        # calls the last run made of it, is the turn under way: a visitor
        # takes no turn for it. The same tool failing twice in a turn, or a
        # sixth such run for one message, ends it in a sentence, for
        # everybody (`page_tools`).
        self._may_go_on()
        answered = self._page_calls.begin(messages, body.get("tools"))
        stopped = (
            self._page_calls.failed_twice(answered)
            or self._page_calls.too_many_rounds(answered)
            if answered
            else ""
        )
        if stopped:
            return self._start_turn(
                lambda: self._say_stopped(messages, stopped),
                run_id=run_id,
                wraps_run=True,
                takes_turn=False,
            )
        # A spec: the chat's conversation is the session's, the files given
        # are put where its agent reads them, and the run is its agent's.
        forwarded = body.get("forwardedProps")
        if isinstance(forwarded, Mapping):
            forwarded = {
                key: value for key, value in forwarded.items() if key != "agent"
            }

        async def work() -> None:
            """The turn."""
            if self.kind == "runtime-agent":
                await self._agent_turn(
                    text, body, bearer, told=header_told, files=files
                )
                return
            said = await self._said_with_files(messages, text, files)
            # What the page answered `host_context`, its `user` the one the
            # host's server signed: never what the page says.
            if reads_user(self.app):
                said = signed_host_context(said, self.user)
            # The profile the conversation is with, and the modes the person
            # is in, for this run only.
            effect = run_effect(self.app, self.profile or None, self.modes)
            run = {
                "state": None,
                "tools": [],
                "context": [],
                **body,
                "threadId": self.uid,
                "runId": self._run_id,
                "messages": said,
                "forwardedProps": forwarded or None,
                **({"model": effect.model} if effect.model else {}),
            }
            await self.forward(
                run,
                bearer=bearer,
                instructions="\n\n".join(
                    part for part in (effect.instructions, header_told) if part
                ),
            )

        return self._start_turn(
            work, run_id=run_id, wraps_run=False, takes_turn=answered is None
        )

    async def _say_stopped(self, messages: List[Dict[str, Any]], sentence: str) -> None:
        """End the turn in a sentence, the agent not run again."""
        from ag_ui.core import (
            TextMessageContentEvent,
            TextMessageEndEvent,
            TextMessageStartEvent,
        )

        message_id = _new_id()
        self.emit(TextMessageStartEvent(message_id=message_id, role="assistant"))
        self.emit(TextMessageContentEvent(message_id=message_id, delta=sentence))
        self.emit(TextMessageEndEvent(message_id=message_id))
        last = messages[-1] if messages else {}
        if last.get("role") == "user":
            self._said_by_person(
                _text_of(last.get("content")), str(last.get("id") or "")
            )
        self._said_by_agent(message_id, sentence)


class _Said(NamedTuple):
    """What was asked and answered in a turn, in words, as its record has it."""

    asked: str
    answered: str


#: The ends of chat turns whose client went before its stream ended, held
#: so that none is collected before it is done.
_CHAT_ENDINGS: "set[asyncio.Task[None]]" = set()


def _last_asked_index(messages: Sequence[Any]) -> int:
    """Where the person's last turn starts in a conversation, or ``-1``."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) for part in message.parts
        ):
            return index
    return -1


def _follow(progress: Progress, event: Mapping[str, Any]) -> None:
    """Take from an AG-UI event what its agent says and does."""
    from agent_runtimes.transports.agui_stream import CUSTOM_PREFIX

    kind = event.get("type")
    if kind == "TEXT_MESSAGE_CONTENT":
        progress.text(str(event.get("delta") or ""), str(event.get("messageId") or ""))
    elif kind == "TOOL_CALL_START":
        progress.called(
            {"id": event.get("toolCallId"), "name": event.get("toolCallName")},
            started=False,
        )
    elif kind == "TOOL_CALL_END":
        progress.called({"id": event.get("toolCallId")})
    elif kind == "CUSTOM" and event.get("name") == f"{CUSTOM_PREFIX}tool_call":
        # A harness's, whole: its arguments too.
        progress.called(event.get("value") or {})
    elif kind == "TOOL_CALL_RESULT":
        content = event.get("content")
        try:
            ended = json.loads(str(content))
        except ValueError:
            ended = None
        if not isinstance(ended, dict) or not {"result", "error"} & ended.keys():
            ended = {"result": content}
        progress.answered({**ended, "id": event.get("toolCallId")})


def _stream_error(chunk: Any) -> str:
    """The error a chunk of a Vercel AI stream says (``{"type": "error",
    "errorText": …}``), or ``""``.
    """
    text = (
        chunk.decode("utf-8", errors="replace")
        if isinstance(chunk, (bytes, bytearray))
        else str(chunk)
    )
    if '"error"' not in text:
        return ""
    for line in text.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            said = json.loads(line[len("data:") :].strip())
        except ValueError:
            continue
        if isinstance(said, dict) and said.get("type") == "error":
            return redact(str(said.get("errorText") or "The run failed."))
    return ""


@dataclass
class ChatTurn:
    """A turn of a session that a protocol's own adapter runs
    (`LiveSession.chat_turn`): what the adapter is given, and the stream the
    turn ends with.
    """

    live: "LiveSession"
    asked: str
    bearer: str
    turns_before: int
    run_id: str
    #: Who posted it (`sessions.authors.author_of`): its person's message is theirs.
    author: Optional[Dict[str, Any]] = None
    #: The token its memory is asked with: its opener's (`LiveSession.memory_token`).
    remembering: str = ""
    #: The ids of the messages said before it (`LiveSession.said_ids`).
    before: Set[str] = field(default_factory=set)
    #: Whether the session cancelled it (`stop`): stopped, interrupted, ended.
    stopped: bool = field(default=False, init=False)
    #: Whether its message was for other agents alone (`LiveSession._for_others`):
    #: the adapter was not run, and no turn of the agent's is recorded.
    for_others: bool = field(default=False, init=False)
    #: Its run, kept if it stops (`SessionsCapability.keeping`).
    _keeping: Optional[TurnKept] = field(default=None, init=False, repr=False)
    _ended: bool = field(default=False, init=False, repr=False)
    #: The task the adapter's run is read in (`stream`), while it runs.
    _run: Optional["asyncio.Task[None]"] = field(default=None, init=False, repr=False)

    @property
    def kept(self) -> Optional[KeptTurn]:
        """What was kept of it when it stopped: what its record is given. Read
        once its run is over, however it ended.
        """
        return self._keeping.kept if self._keeping is not None else None

    @property
    def conversation(self) -> Tuple[Any, str, str]:
        """What the adapter holds the history with: the session's store, the
        scope it is kept under and the conversation's id — the session's uid,
        whatever the chat called it.
        """
        return self.live.sessions.store, self.live.scope, self.live.uid

    async def ended(self, failed: str = "") -> None:
        """The turn ended: once, whoever says so. ``failed`` is told without a
        credential.
        """
        if self._ended:
            return
        self._ended = True
        await self.live._chat_turn_ended(self, redact(failed))

    def left(self, failed: str = "") -> None:
        """The request went before the turn ended (its client gone, the
        request cancelled): the turn ends in a task of its own, which what
        cancels the request does not reach.
        """
        try:
            ending = asyncio.get_running_loop().create_task(self.ended(failed))
        except RuntimeError:
            return
        _CHAT_ENDINGS.add(ending)
        ending.add_done_callback(_CHAT_ENDINGS.discard)

    async def stop(self) -> None:
        """The session cancels the turn (`LiveSession._close`): the adapter's
        run — its model call, its tools — is cancelled and waited for, so
        nothing of it runs or saves after what cancelled it goes on; its
        stream ends there. A turn whose run has not started is not run.
        """
        self.stopped = True
        run = self._run
        if run is not None and not run.done() and run is not asyncio.current_task():
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)

    async def stream(self, body: AsyncIterator[Any]) -> AsyncIterator[Any]:
        """The adapter's stream, passed on; as it ends the session is brought
        up to date before the response does, so a client that has the whole
        answer finds its turn in the session. A client gone before the end
        leaves the turn to end on its own.

        The adapter's run is read in a task of the turn's own, which the
        session cancels and waits for when it is stopped, interrupted or
        ended (`stop`): the response only passes on what that task read.
        """
        from agent_runtimes.agents.memory import remember_for
        from agent_runtimes.sessions.capability import _SAVING_ELSEWHERE

        if self.stopped:
            # The session was stopped before the run started: it is not run.
            await _closed(body)
            await self.ended()
            return
        said: "asyncio.Queue[Any]" = asyncio.Queue(maxsize=_CHAT_CHUNKS_AHEAD)
        reading = True

        async def run() -> None:
            """The adapter's run, read to its end; the turn ended with it."""
            failed = ""
            raised: Optional[BaseException] = None
            cancelled = False
            # The adapter saves the run to the store: the capability's own
            # hook leaves it to it.
            _SAVING_ELSEWHERE.set(True)
            # What the person asked is its poster's, whatever the client said.
            enter_posting(self.author)
            # The run is in its session, as any turn's is (`_start_turn`):
            # what reads the run's session — its memory above all — has it,
            # on the chat's second request as on its first.
            self.live.recorder.start(self.live.uid, facts=self.live.facts())
            # It remembers for whoever opened the session, as any turn does.
            remember_for(self.live.opened_by, self.remembering)
            try:
                # The agents its message names run beside it, or in its
                # agent's place when it names only them (`_for_others`).
                if await self.live._for_others(self.asked, self.run_id):
                    self.for_others = True
                    # Kept here, the adapter not run: in the store before
                    # the turn's end loads the conversation again.
                    self.live._said_by_person(self.asked, self.run_id, for_others=True)
                    await self.live._sync()
                    for chunk in _empty_chat_stream(_new_id()):
                        await said.put(chunk)
                else:
                    store, scope, uid = self.conversation
                    async with self.live.sessions.keeping(
                        uid, scope=scope, asked=self.asked
                    ) as turn:
                        self._keeping = turn
                        try:
                            async for chunk in body:
                                if not failed:
                                    failed = _stream_error(chunk)
                                    if failed:
                                        await turn.keep(failed)
                                await said.put(chunk)
                            turn.answered()
                        finally:
                            # The run is over before its turn is kept.
                            await _closed(body)
            except asyncio.CancelledError:
                cancelled = True
            except Exception as error:  # noqa: BLE001 - said in the turn's event, raised to the response as it was
                failed = f"The turn failed: {redact(str(error))}"
                raised = error
            finally:
                await _closed(body)
                await self.ended(failed)
                if reading:
                    if cancelled:
                        # Cut: what was read and not passed on is not said.
                        while not said.empty():
                            said.get_nowait()
                        said.put_nowait(_ChatEnd(None))
                    else:
                        await said.put(_ChatEnd(raised))

        self._run = asyncio.get_running_loop().create_task(run())
        _CHAT_ENDINGS.add(self._run)
        self._run.add_done_callback(_CHAT_ENDINGS.discard)
        try:
            while True:
                chunk = await said.get()
                if isinstance(chunk, _ChatEnd):
                    if chunk.raised is not None:
                        raise chunk.raised
                    return
                yield chunk
        finally:
            reading = False
            if not self._ended and not self._run.done():
                # The client went before the end: the run is cancelled, and
                # the turn ends in its own task, which what cancels the
                # request does not reach.
                self._run.cancel()


#: How many chunks of a chat's stream are read ahead of the response.
_CHAT_CHUNKS_AHEAD = 64


def _empty_chat_stream(message_id: str) -> List[str]:
    """A Vercel AI stream that says nothing: started, finished, done. What a
    chat reads when its message was for other agents alone
    (`LiveSession._for_others`): its turn ended, with no answer of the
    session's own agent.
    """
    from pydantic_ai.ui.vercel_ai.response_types import (
        DoneChunk,
        FinishChunk,
        StartChunk,
    )

    return [
        f"data: {chunk.encode(_VERCEL_AI_SDK)}\n\n"
        for chunk in (
            StartChunk(message_id=message_id),
            FinishChunk(finish_reason="stop"),
            DoneChunk(),
        )
    ]


#: The Vercel AI SDK version the chunks of `_empty_chat_stream` are written for.
_VERCEL_AI_SDK = 5


@dataclass(frozen=True)
class _ChatEnd:
    """The end of a chat turn's stream, and what its run raised."""

    raised: Optional[BaseException]


async def _closed(body: AsyncIterator[Any]) -> None:
    """Close an adapter's stream, so nothing of its run is left going."""
    close = getattr(body, "aclose", None)
    if close is None:
        return
    try:
        await close()
    except Exception as error:  # noqa: BLE001 - closing says nothing of the turn
        logger.debug("A chat's stream did not close: %s", redact(str(error)))


def scope_of(caller: Caller) -> str:
    """Whose a session is in the store: a person's or a host's by their uid;
    an embed's or a host's visitor by their visit (one visit never reaches
    another's); anybody else's by their kind and uid (a visitor not signed
    in, a principal); the machine itself ``local``.
    """
    if caller.kind in ("person", "host"):
        return str(caller.uid or "")
    visit = str(getattr(caller, "visit", "") or "")
    said = f"{caller.kind}:{caller.uid}" if caller.uid else str(caller.kind)
    return f"{said}:{visit}" if visit else said


def scope_for(caller: Caller) -> Optional[str]:
    """What a caller reads sessions of: their own scope; the machine itself every session."""
    return None if caller.kind == "local" else scope_of(caller)


def agent_owner_uid(instance: Optional[Mapping[str, Any]]) -> str:
    """The account the agent a session is of belongs to, or ``""`` when unknown.

    A deployment's: its owner, as the token of its principal held here says
    (`principal.owner_of`), never as a caller says. A Preview's: the account
    the runtime is assigned to (`callers.runtime_owner_uid`).
    """
    from agent_runtimes.agents.callers import runtime_owner_uid
    from agent_runtimes.agents.principal import deployment_of, owner_of

    deployment = deployment_of(instance)
    return owner_of(deployment) if deployment else runtime_owner_uid()


def owner_can_read(instance: Optional[Mapping[str, Any]], person: Caller) -> bool:
    """Whether the agent's owner, somebody other than ``person``, reads ``person``'s session of it.

    A person's or a host's person's session of an agent that is another
    account's (a collaborator's, on the owner's runtime): its owner reads it,
    and joins it to post in it, so the chat tells them.
    """
    if person.kind not in ("person", "host") or not person.uid:
        return False
    owner = agent_owner_uid(instance)
    return bool(owner) and owner != person.uid


def thread_of(messages: Sequence[Any]) -> List[Dict[str, Any]]:
    """A conversation's messages as AG-UI messages, as a snapshot says them:
    each of the person's with its ``author`` (``null`` for one kept before
    authors were stamped) and AG-UI's ``name``, the author's.
    """
    thread: List[Dict[str, Any]] = []
    for message in _snapshot(messages):
        said = message.model_dump(mode="json", by_alias=True, exclude_none=True)
        if said.get("role") == "user":
            said[AUTHOR_KEY] = getattr(message, AUTHOR_KEY, None)
        thread.append(said)
    return thread


def _id_of(message: Any) -> str:
    """The AG-UI id a message was said under, or ``""``."""
    return str((getattr(message, "metadata", None) or {}).get("id") or "")


def _kept_for_others(said: ModelRequest, text: str) -> None:
    """Keep, in place, a person's message for other agents alone as every
    model reading the conversation is to read it: quoted under who posted it
    and for which agents (`agent_teams.mentions.envelope.quoted_post`), as
    another agent's post is, its metadata naming the agents
    (`agent_teams.mentions.contract.FOR_AGENTS_KEY`). People read it as it
    was said (`_said_words`).
    """
    from agent_teams.mentions.contract import FOR_AGENTS_KEY
    from agent_teams.mentions.envelope import quoted_post
    from agent_teams.mentions.names import named_in

    names = named_in(text)
    said.parts = [UserPromptPart(quoted_post(author_said(said) or {}, text, to=names))]
    said.metadata = {**(said.metadata or {}), FOR_AGENTS_KEY: names}


def _said_words(message: Any) -> str:
    """What a person's or an agent's message says, as people read it: one
    kept quoted for every model that reads it — another agent's post
    (`agent_runtimes.sessions.team_sends`), a person's message for other agents alone
    (`_kept_for_others`) — with its quote taken away.
    """
    from agent_teams.mentions.contract import FOR_AGENTS_KEY
    from agent_teams.mentions.envelope import unquoted_post

    words = _words_of(message)
    metadata = getattr(message, "metadata", None) or {}
    if (author_said(message) or {}).get("kind") == "agent" or metadata.get(
        FOR_AGENTS_KEY
    ):
        return unquoted_post(words)
    return words


def _words_of(message: Any) -> str:
    """What a message says: a request's user prompts, a response's text."""
    if isinstance(message, ModelRequest):
        return "\n".join(
            part.content if isinstance(part.content, str) else _text_of(part.content)
            for part in message.parts
            if isinstance(part, UserPromptPart)
        )
    if isinstance(message, ModelResponse):
        return "".join(
            part.content for part in message.parts if isinstance(part, TextPart)
        )
    return ""


def _spoken_turns(messages: Sequence[Any]) -> List[Dict[str, str]]:
    """The conversation as ``{role, content}`` turns, its words only: what
    the person asked and what was answered, a message that only shows
    something left out.
    """
    turns: List[Dict[str, str]] = []
    for message in messages:
        metadata = getattr(message, "metadata", None) or {}
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) for part in message.parts
        ):
            turns.append({"role": "user", "content": _words_of(message)})
        elif isinstance(message, ModelResponse) and not metadata.get("shows"):
            text = _words_of(message)
            if text:
                turns.append({"role": "assistant", "content": text})
    return turns


def _snapshot(messages: Sequence[Any]) -> List[Any]:
    """The conversation as AG-UI messages, for a snapshot: its words only,
    each under the id it was said with when it has one.

    What a message showed is said on the ui socket (RU-W), shown
    again from the hub, and again by a resume.
    """
    from ag_ui.core import AssistantMessage, UserMessage

    shown: List[Any] = []
    for index, message in enumerate(messages):
        metadata = getattr(message, "metadata", None) or {}
        message_id = str(metadata.get("id") or f"m{index}")
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) for part in message.parts
        ):
            # Who said it (`sessions.authors`): AG-UI's own ``name``, and the
            # whole author beside it; none for a message kept before.
            author = author_said(message)
            # Kept quoted, for every model that reads it: people read what
            # was said.
            words = _said_words(message)
            shown.append(
                UserMessage(
                    id=message_id,
                    content=words,
                    name=(author or {}).get("name") or None,
                    **{AUTHOR_KEY: author},
                )
            )
        elif isinstance(message, ModelResponse):
            text = _words_of(message)
            if text:
                shown.append(
                    AssistantMessage(
                        id=message_id, content=text, name=metadata.get("name") or None
                    )
                )
    return shown


# --- the sessions of this runtime ------------------------------------------------------

_SESSIONS: Dict[str, LiveSession] = {}

#: The sounds being sent to be kept, held until sent.
_KEEPING: "set[asyncio.Future[None]]" = set()

#: The ui channel of every session of this runtime (RU-W): each
#: session's ops, numbered and kept, for the page's WebSocket
#: (``/api/v1/agents/ui``, `agent_runtimes.routes.agentspecs`).
UI_HUB = UiHub()


def _tell_presence(session_uid: str, people: List[Dict[str, Any]]) -> None:
    """Tell everybody connected to a session who is in it now: a ``meta``
    op on its ui socket, of id ``presence``, its body ``{presence: [...]}``
    (`sessions.presence`), the whole list each time; with its attached
    agents that are away (``away``).
    """
    UI_HUB.emit(
        MetaOp(
            scope=session_uid,
            id=PRESENCE_KEY,
            body={PRESENCE_KEY: people, AWAY_KEY: PRESENCE.away(session_uid)},
        )
    )


#: Who is in each session of this runtime now, and from where
#: (`sessions.presence`): its ui sockets and the turns posted, told on the
#: session's ui socket as it changes.
PRESENCE = SessionPresence(tell=_tell_presence)

#: The files the pages of this runtime's sessions uploaded:
#: by conversation and ref, for whoever uploaded them, each with a signed url
#: (``/api/v1/agents/files``, `agent_runtimes.routes.agentspecs`).
UI_FILES = UiFiles(secrets.token_bytes(32), max_file=MAX_FILE_BYTES)

#: Where a file's signed url points, on this runtime.
FILES_PREFIX = "/api/v1/agents/files"

#: How many presses checked on the socket may wait for their run.
MAX_PRESSES = 16


async def _rebind_through_configure(
    live: "LiveSession", agent: str, request: Any
) -> None:
    """Bind another agentspec to the session's agent in place — through
    `configure-from-spec`, the one way to reconfigure a running agent:
    the old agent is deleted (a harness's process ended, its row kept) and the
    new one created under the same id, with the same agent.
    """
    from agent_runtimes.routes.agents import (
        ConfigureFromSpecRequest,
        configure_from_spec_endpoint,
        get_stored_agent_spec,
    )

    stored = get_stored_agent_spec(live.agent_id) or {}
    await configure_from_spec_endpoint(
        request,
        ConfigureFromSpecRequest(
            agent_spec_id=agent,
            agent_id=live.agent_id,
            agentspec=stored.get("agentspec"),
            agentspec_instance=stored.get("agentspec_instance"),
        ),
    )


Rebinder = Callable[["LiveSession", str, Any], Awaitable[None]]

#: What binds another agent to a session's agent: configure-from-spec, or a test's double.
_rebinder: Dict[str, Rebinder] = {"rebind": _rebind_through_configure}


def use_rebinder(rebinder: Optional[Rebinder]) -> None:
    """What rebinds a session's agent on a swap; ``None`` for configure-from-spec (a test)."""
    _rebinder["rebind"] = rebinder or _rebind_through_configure


async def rebind(live: "LiveSession", agent: str, request: Any) -> None:
    """Rebind through what is installed."""
    await _rebinder["rebind"](live, agent, request)


async def run_hooks(
    event: str, session: "LiveSession", facts: Mapping[str, Any]
) -> None:
    """The ``session.hook`` contributions before an operation: a
    refusal is the operation's, in the hook's sentence.

    Raises
    ------
    SessionRefused
        A hook refused (its status and sentence), or failed (500, naming it).
    """
    from agent_runtimes.agents.session_hooks import HookFailed, fire
    from agent_runtimes.plugins.points import HookRefused

    try:
        await fire(event, session, facts)
    except HookRefused as refused:
        raise SessionRefused(refused.status, refused.reason) from None
    except HookFailed as failed:
        raise SessionRefused(500, str(failed)) from None


def _forget_attached(session: str) -> None:
    """The attached agents of a session, and what was counted of them, go with it."""
    from agent_runtimes.sessions.attached import forget

    forget(session)


def _forget_rules(session: str) -> None:
    """The person's rules of a session go with it."""
    from agent_runtimes.guardrails.session_rules import session_rules

    session_rules().forget(session)


#: What one caller may ask of the session API in an hour,
#: by operation: a fork, an export of a conversation whole, an import of
#: one. Past the budget, 429 in a sentence that says when it resets; the
#: refusal is in the source session's record.
SESSION_BUDGETS: Dict[str, int] = {"fork": 20, "export": 20, "import": 10}

#: The budget's hour, in seconds.
BUDGET_HOUR = 3600.0

#: When each caller spent each operation, within the hour: ``(operation, caller)``.
_SPENT: Dict[Tuple[str, str], Deque[float]] = {}

#: The clock the budget reads; a test sets it.
_CLOCK: Callable[[], float] = time.time


def spend_budget(operation: str, caller: Caller) -> None:
    """Count one ``operation`` of ``caller``'s against the hour's budget.

    Parameters
    ----------
    operation : str
        One of `SESSION_BUDGETS`: ``fork``, ``export`` or ``import``.
    caller : Caller
        Who asks; the budget is theirs, by kind and uid.

    Raises
    ------
    SessionRefused
        429, when the hour's budget is spent, naming when it resets.
    """
    allowed = SESSION_BUDGETS[operation]
    spent = _SPENT.setdefault((operation, f"{caller.kind}:{caller.uid}"), deque())
    now = _CLOCK()
    while spent and spent[0] <= now - BUDGET_HOUR:
        spent.popleft()
    if len(spent) >= allowed:
        resets = datetime.fromtimestamp(spent[0] + BUDGET_HOUR, timezone.utc)
        raise SessionRefused(
            429,
            f"You have asked {allowed} {operation}s this hour, the most the budget "
            f"allows: it resets at {resets:%H:%M} UTC.",
        )
    spent.append(now)


async def refused_by_budget(
    source: "LiveSession", operation: str, caller: Caller, refused: "SessionRefused"
) -> None:
    """Say a refusal of the budget in the source session's record before the refusal is answered."""
    source.recorder.refused(
        source.uid, operation=operation, by=caller.uid, sentence=refused.reason
    )
    await source.recorder.settled(source.uid)


def session_of(uid: str) -> Optional[LiveSession]:
    """A session of this runtime, by uid, or None."""
    return _SESSIONS.get(uid)


def forget_sessions() -> None:
    """Forget every session, and the code it was given to run (a test)."""
    global UI_HUB, UI_FILES, PRESENCE
    UI_HUB = UiHub()
    PRESENCE = SessionPresence(tell=_tell_presence)
    UI_FILES = UiFiles(secrets.token_bytes(32), max_file=MAX_FILE_BYTES)
    _SESSIONS.clear()
    _RESUMING.clear()
    _SERVED.clear()
    _AGENT_CODE.clear()
    from agent_runtimes.guardrails.session_rules import forget_session_rules

    forget_session_rules()
    from agent_runtimes.guardrails.session_use import session_uses

    session_uses().clear()
    _SPENT.clear()


def agent_app(agent_id: str) -> Tuple[AgentSpec, Dict[str, Any]]:
    """The agent an agent of this runtime runs, and the instance it serves.

    Raises
    ------
    SessionRefused
        When there is no such agent, or it runs no agent.
    """
    from agent_runtimes.agents.loading import load_agent
    from agent_runtimes.routes.agents import get_stored_agent_spec

    stored = get_stored_agent_spec(agent_id)
    if not stored:
        raise SessionRefused(404, f"There is no agent {agent_id} on this runtime.")
    spec = stored.get("agentspec")
    if not spec:
        raise SessionRefused(404, f"The agent {agent_id} runs no agent.")
    return load_agent(spec), dict(stored.get("agentspec_instance") or {})


def agui_app_of(agent_id: str) -> Any:
    """The AG-UI app a session's turns run through, made for the agent when
    it has none: an agent whose page talks to it over another transport
    (the web's agent page uses Vercel AI) runs its sessions over AG-UI all
    the same. Its tools that ask for an approval ask for it here too.
    ``None`` when the runtime holds no such agent.
    """
    from agent_runtimes.routes.acp import _agents
    from agent_runtimes.routes.agents import (
        _is_tool_approvals_disabled,
        get_stored_agent_spec,
    )
    from agent_runtimes.routes.agui import get_agui_app, register_agui_agent
    from agent_runtimes.services.runtime_tools import tools_requiring_approval_ids
    from agent_runtimes.transports import AGUITransport

    app = get_agui_app(agent_id)
    if app is not None or agent_id not in _agents:
        return app
    stored = get_stored_agent_spec(agent_id) or {}
    approvals = (
        []
        if _is_tool_approvals_disabled(stored.get("disable_tool_approvals"))
        else tools_requiring_approval_ids(stored.get("backend_tools") or [])
    )
    register_agui_agent(
        agent_id,
        AGUITransport(
            _agents[agent_id][0], agent_id=agent_id, approval_tool_ids=approvals
        ),
    )
    return get_agui_app(agent_id)


def session_app(agent_id: str) -> Tuple[AgentSpec, Dict[str, Any]]:
    """What a session opened on an agent of this runtime is a session of: the
    agent the agent runs (`agent_app`), or, for an agent made without
    an agent spec, the agent of that one agent (`agent_as_app`).

    Raises
    ------
    SessionRefused
        When there is no such agent.
    """
    from agent_runtimes.routes.agents import get_stored_agent_spec

    stored = get_stored_agent_spec(agent_id)
    if stored and not stored.get("agentspec"):
        return agent_as_app(agent_id, stored)
    return agent_app(agent_id)


def agent_as_app(
    agent_id: str, stored: Mapping[str, Any]
) -> Tuple[AgentSpec, Dict[str, Any]]:
    """An agent made without an agent spec, as the agent of that one
    agent: a chat with it, its conversations and actions kept, named in the
    record ``agent:<agentspec id>`` — so its conversations are sessions as
    an agent's are: listed, paused, resumed and ended the same way.
    """
    spec_id = str(stored.get("agent_spec_id") or agent_id)
    app = AgentSpec(
        id=spec_id,
        name=str(stored.get("name") or spec_id),
        kind="chat",
        description=str(stored.get("description") or ""),
        record=AgentRecordSpec(include=["conversations", "actions"]),
    )
    return app, {"agentspec_uid": agentspec_uid_of_runtime_agent(spec_id)}


def _agent_maker(agent_id: str) -> Callable[[Session], SessionAgent]:
    """The agent a Python agent's code calls: the one the runtime made for it."""

    def make(session: Session) -> SessionAgent:
        """The runtime's agent of the agent, for this session."""
        from agent_runtimes.routes.agents import get_stored_agent_spec
        from agent_runtimes.routes.agui import get_agui_adapter

        adapter = get_agui_adapter(agent_id)
        if adapter is None:
            raise SessionRefused(
                410, f"The agent of {session.app.name} is no longer on this runtime."
            )
        stored = get_stored_agent_spec(agent_id) or {}
        return SessionAgent(
            app=session.app,
            agent=adapter._get_pydantic_agent(),
            session_id=session.uid,
            # Made with the agent's rules, checks and record already.
            capabilities=[],
            toolsets=list(adapter._get_runtime_toolsets()),
            # A model its modes choose is called as the agent's own is: through
            # its provider, naming the instance it serves.
            inference_provider=stored.get("inference_provider") or None,
            agentspec_instance=dict(stored.get("agentspec_instance") or {}) or None,
        )

    return make


async def new_session(
    *,
    agent_id: str,
    app: AgentSpec,
    instance: Mapping[str, Any],
    opened_by: Caller,
    acts_as: Dict[str, str],
    settings: Optional[Mapping[str, Any]] = None,
    uid: str = "",
    profile: str = "",
    user: Optional[HostUser] = None,
    name: str = "",
    runs_on: Optional[Mapping[str, Any]] = None,
    locality: str = "",
    mode: str = "",
) -> LiveSession:
    """A session of the agent an agent extends on this runtime, opened in
    the agent's store and held by uid.

    ``user`` is the user the host's server signed, embedded
    (`host_user_of`): verified before it is made. ``locality`` says what
    the session is when it is not the agent's own (a cloud session
    transferred to a local agent). ``mode`` is its mode, ``team`` or
    ``session``, fixed for its life: ``team`` when none is said.

    Raises
    ------
    SessionRefused
        For a uid that is not a ULID, or is taken (held, or kept in the
        store); a mode that is none; settings its inputs refuse; an agent
        that keeps no sessions.
    """
    sessions = sessions_of(agent_id)
    if sessions is None:
        raise SessionRefused(
            409, f"The agent {agent_id} keeps no sessions: it was made without them."
        )
    if uid:
        try:
            uid = ulid_or_refused(uid)
        except SessionsRefused as refused:
            raise SessionRefused(refused.status, refused.reason) from None
    uid = uid or new_session_uid()
    if uid in _SESSIONS:
        raise SessionRefused(409, f"Session {uid} is already open.")
    try:
        values = form_values(app.interface.settings, dict(settings or {}))
    except InvalidAnswer as wrong:
        raise SessionRefused(422, str(wrong)) from None
    if profile:
        try:
            profile_choice(app, profile)
        except ValueError as wrong:
            raise SessionRefused(422, str(wrong)) from None
    recorder = agent_recorder(agent_id) or AgentRecorder(
        app=app,
        agentspec_uid=str(instance.get("agentspec_uid") or ""),
        deployment_uid=str(instance.get("deployment_uid") or ""),
        version=int(instance.get("version") or 0),
    )
    # Who opened it, on its record: a person the runtime
    # verified; an embed's visitor or one not signed in is nobody known.
    # A host's person opened it as themselves.
    # By name too, when their token says it: who it signs for.
    recorder.opened(
        uid,
        opened_by.uid if opened_by.kind in ("person", "host") else "",
        name=opened_by.name if opened_by.kind in ("person", "host") else "",
    )
    # Who it acts for, embedded, as the host's server signed them.
    recorder.signed(uid, {"sub": user.sub, "name": user.name} if user else None)
    try:
        info = await sessions.open(
            scope=scope_of(opened_by),
            name=name,
            session_uid=uid,
            locality=locality or None,
            mode=mode or None,
        )
        history = await sessions.conversation(uid)
    except SessionsRefused as refused:
        raise SessionRefused(refused.status, refused.reason) from None
    live = LiveSession(
        uid=uid,
        agent_id=agent_id,
        app=app,
        instance=dict(instance),
        opened_by=opened_by,
        acts_as=acts_as,
        recorder=recorder,
        sessions=sessions,
        history=history,
        info=info,
        settings=values,
        profile=profile,
        user=user,
        name=info.name,
        runs_on=dict(runs_on) if runs_on else runtime_runs_on(),
    )
    _with_code(live, agent_id, app, recorder)
    _SESSIONS[uid] = live
    # Its details in the store from the start: a listing says what it is.
    await live._sync()
    # On Datalayer, the Operator's AgentSession object, before the first run
    # (`sessions.platform`): a local runtime does nothing here.
    from agent_runtimes.sessions.platform import open_on_platform

    await open_on_platform(live, get_request_user_jwt() or "")
    return live


async def held_from_store(
    *,
    agent_id: str,
    app: AgentSpec,
    instance: Mapping[str, Any],
    opened_by: Caller,
    acts_as: Dict[str, str],
    uid: str,
    user: Optional[HostUser] = None,
    runs_on: Optional[Mapping[str, Any]] = None,
    before_held: Optional[Callable[[LiveSession], Awaitable[None]]] = None,
) -> LiveSession:
    """A session the store keeps and this runtime does not hold — paused
    here earlier, imported on a resume, transferred — held again, paused,
    until its ``resume`` runs: its conversation loaded, its settings, files,
    rules, name and what else the store kept of it given back.

    ``before_held`` is awaited with the session made and not yet held (the
    platform told of it, say): no request finds the session before it
    returns, and one it raises from is never held — paused in the store
    still, held again by its next resume.

    Raises
    ------
    SessionRefused
        404 when the store keeps no such session of this caller's; 409 when
        it is held already; an agent that keeps no sessions.
    """
    sessions = sessions_of(agent_id)
    if sessions is None:
        raise SessionRefused(
            409, f"The agent {agent_id} keeps no sessions: it was made without them."
        )
    if uid in _SESSIONS:
        raise SessionRefused(409, f"Session {uid} is already open.")
    try:
        info = await sessions.get(uid, scope=scope_for(opened_by))
        history = await sessions.conversation(uid)
    except SessionsRefused as refused:
        raise SessionRefused(refused.status, refused.reason) from None
    kept = info.metadata
    recorder = agent_recorder(agent_id) or AgentRecorder(
        app=app,
        agentspec_uid=str(instance.get("agentspec_uid") or ""),
        deployment_uid=str(instance.get("deployment_uid") or ""),
        version=int(instance.get("version") or 0),
    )
    recorder.opened(
        uid,
        opened_by.uid if opened_by.kind in ("person", "host") else "",
        name=opened_by.name if opened_by.kind in ("person", "host") else "",
    )
    recorder.signed(uid, {"sub": user.sub, "name": user.name} if user else None)
    try:
        settings = form_values(app.interface.settings, dict(kept.get("settings") or {}))
    except InvalidAnswer as wrong:
        raise SessionRefused(422, str(wrong)) from None
    live = LiveSession(
        uid=uid,
        agent_id=agent_id,
        app=app,
        instance=dict(instance),
        opened_by=opened_by,
        acts_as=acts_as,
        recorder=recorder,
        sessions=sessions,
        history=history,
        info=info,
        settings=settings,
        modes=dict(kept.get("modes") or {}),
        profile=str(kept.get("profile") or ""),
        user=user,
        name=info.name,
        files=[dict(item) for item in (kept.get("files") or [])],
        resumed=True,
        remembered_turns=int(kept.get("remembered_turns") or 0),
        runs_on=dict(runs_on) if runs_on else runtime_runs_on(),
    )
    bound = str(kept.get("agent") or "")
    if bound and bound != live.agent_spec:
        live.bound_agent = bound
    _with_code(live, agent_id, app, recorder)
    live.state = "paused"
    apply_rules(live, list(kept.get("rules") or []))
    from agent_runtimes.guardrails.session_use import session_uses

    session_uses().restore(uid, agent_id, dict(kept.get("used") or {}))
    if before_held is not None:
        await before_held(live)
        if uid in _SESSIONS:
            raise SessionRefused(409, f"Session {uid} is already open.")
    _SESSIONS[uid] = live
    return live


#: How long a resume waits for another resume of the same session, from the
#: store, before it is refused: longer than the platform is waited for.
RESUME_WAIT_SECONDS = 30.0

#: The sessions being held again from the store, each with its lock and how
#: many resumes hold or wait for it: an entry lives as long as one does.
_RESUMING: Dict[str, List[Any]] = {}


@asynccontextmanager
async def resuming(uid: str) -> AsyncIterator[None]:
    """
    One resume of a session from the store at a time, per session.

    A second resume of the same session waits here for the first, then finds
    the session held, or held by nobody when the first was refused. Sessions
    do not wait for one another, and a session this runtime holds never
    comes here.

    Parameters
    ----------
    uid : str
        The session resumed from the store.

    Raises
    ------
    SessionRefused
        409 when the resume before it did not end within `RESUME_WAIT_SECONDS`.
    """
    entry = _RESUMING.setdefault(uid, [asyncio.Lock(), 0])
    entry[1] += 1
    try:
        try:
            await asyncio.wait_for(entry[0].acquire(), RESUME_WAIT_SECONDS)
        except asyncio.TimeoutError:
            raise SessionRefused(
                409, f"Session {uid} is being resumed by another request. Try again."
            ) from None
        try:
            yield
        finally:
            entry[0].release()
    finally:
        entry[1] -= 1
        if not entry[1] and _RESUMING.get(uid) is entry:
            del _RESUMING[uid]


def _with_code(
    live: LiveSession, agent_id: str, app: AgentSpec, recorder: AgentRecorder
) -> None:
    """The code of a Python agent, in front of the session."""
    application = code_of(app, agent_id)
    if application is not None:
        from agent_runtimes.agents.application import AgentspecHost

        live.host = AgentspecHost(
            application,
            live,
            recorder=recorder,
            agent_maker=_agent_maker(agent_id),
        )


async def pause_held() -> List[str]:
    """Pause every open session this runtime holds, as it stops gracefully:
    each is paused in its store before the runtime goes, so a listing says
    the truth. The uids paused.
    """
    paused: List[str] = []
    for live in list(_SESSIONS.values()):
        if live.state != "open":
            continue
        try:
            await live.stop()
            await live.recorder.settled(live.uid)
            paused.append(live.uid)
        except Exception as error:  # noqa: BLE001 - said, the rest still paused
            logger.warning(
                "Session %s was not paused as the runtime stops: %s", live.uid, error
            )
    return paused


def apply_rules(live: "LiveSession", rules: List[Dict[str, Any]]) -> List[str]:
    """The record's rules applied to a resumed session; the names of those refused."""
    from agent_shield.rules.bridge import rules_policy
    from agent_shield.rules.session import rule_from

    from agent_runtimes.agents.rules import as_read
    from agent_runtimes.guardrails.session_rules import above_a_session, session_rules

    refused: List[str] = []
    for data in rules:
        try:
            session_rules().add(
                live.uid,
                rule_from(data),
                agent=rules_policy(as_read(live.app)),
                above=above_a_session(),
            )
        except Exception as wrong:  # noqa: BLE001 - said, the rest applied
            logger.warning(
                "The rule %r of session %s was not applied again: %s",
                data.get("name"),
                live.uid,
                wrong,
            )
            refused.append(str(data.get("name") or ""))
    return refused


__all__ = [
    "FILES_DIR",
    "MAX_FILE_BYTES",
    "MAX_TEXT_CHARACTERS",
    "STATES",
    "TURNS",
    "MAX_PRESSES",
    "QUESTION_DISPLAY_TYPE",
    "STEP_DISPLAY_TYPE",
    "SAID_KEY",
    "PRESENCE",
    "UI_HUB",
    "WINDOW_MESSAGE",
    "LiveSession",
    "QuestionShown",
    "StepShown",
    "SessionRefused",
    "agent_app",
    "check_state",
    "code_of",
    "serve_agent_code",
    "NAME_LIMIT",
    "apply_rules",
    "first_line_name",
    "forget_sessions",
    "given_files",
    "held_from_store",
    "is_text",
    "new_session",
    "new_session_uid",
    "pause_held",
    "placed_in_words",
    "put_in_sandbox",
    "question_in_words",
    "question_of",
    "rebind",
    "run_hooks",
    "scope_for",
    "scope_of",
    "session_of",
    "request_came_from",
    "set_request_channel",
    "spend_budget",
    "refused_by_budget",
    "resuming",
    "SESSION_BUDGETS",
    "BUDGET_HOUR",
    "text_in_words",
    "use_rebinder",
]
