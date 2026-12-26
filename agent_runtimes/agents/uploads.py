# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What a person sends an agent: images, files, audio.

A file reaches an agent three ways, and each is limited by what asked
for it:

- **asked by its code** — ``session.ask(FileQuestion(...))`` — and limited by
  the question's ``accept`` and ``max_bytes``;
- **asked by its page** — a File upload block, its ``accept`` and ``max_mb``
  — and sent with the block's action;
- **sent without being asked** — attached in the composer to a message —
  and limited by the agent spec's ``interface.uploads``: the kinds it takes, each
  with its largest size, and how many at once. An agent spec that names no
  ``uploads`` takes `DEFAULT_UPLOADS` — images, recordings, PDFs and text
  files — unless its page asks for its files (a File upload block): then
  its page says what it takes, and the composer none. Whatever the spec says, the files sent at once are
  `MAX_TOTAL_MB` together at most.

The page refuses what these do not take before it is sent; the runtime
refuses it again here, in the same sentences, when it was sent all the same.

The rules are agentspecs' (``AgentUploads.kind_of``, ``refusal``, ``too_many``,
``upload_kind_takes``), said again here on the runtime's types.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from agent_runtimes.types import AgentSpec, AgentUploadKindSpec, AgentUploadsSpec

#: The component of a page that asks for a file.
FILE_UPLOAD = "FileUpload"

#: What a File upload block takes when it does not say, in megabytes.
FILE_UPLOAD_MAX_MB = 25.0


#: The most the files sent with one message weigh together, in megabytes.
MAX_TOTAL_MB = 25.0

#: The largest file one message carries, in megabytes, and the most files:
#: agentspecs' ceilings for ``interface.uploads``.
MAX_FILE_MB = 25.0
MAX_FILES = 20

#: The largest text file, in megabytes: a text file goes in the message.
TEXT_MAX_MB = 0.5

#: The kinds of file read as text (`sessions.is_text`), by type and extension.
TEXT_KINDS: Tuple[str, ...] = (
    "text/*",
    "application/json",
    "application/xml",
    "application/yaml",
    "application/x-yaml",
    "application/csv",
    ".csv",
    ".tsv",
    ".txt",
    ".md",
    ".json",
    ".jsonl",
    ".xml",
    ".yaml",
    ".yml",
    ".log",
)

#: What an agent whose spec names no ``interface.uploads`` takes in its
#: composer: images, recordings and PDFs of 10 MB each, which its model is
#: given whole, and text files, which go in the message; five at once.
DEFAULT_UPLOADS = AgentUploadsSpec(
    kinds=[
        AgentUploadKindSpec(type="image/*", max_mb=10),
        AgentUploadKindSpec(type="audio/*", max_mb=10),
        AgentUploadKindSpec(type="application/pdf", max_mb=10),
        *(AgentUploadKindSpec(type=kind, max_mb=TEXT_MAX_MB) for kind in TEXT_KINDS),
    ],
    max_files=5,
)


def uploads_of(app: AgentSpec) -> Optional[AgentUploadsSpec]:
    """What an agent takes in its composer: its spec's ``interface.uploads``;
    else none when its page asks for its files (`page_asks`); else
    `DEFAULT_UPLOADS`.
    """
    if app.interface.uploads is not None:
        return app.interface.uploads
    if page_asks(app):
        return None
    return DEFAULT_UPLOADS


def kind_takes(kind: str, name: str, media_type: str) -> bool:
    """Whether a kind of file takes a file: an extension (``.csv``) by its
    name, a media type (``application/pdf``) or a family (``image/*``) by its
    type.
    """
    kind = kind.strip().lower()
    if kind.startswith("."):
        return name.lower().endswith(kind)
    wanted = (media_type or "").split(";", 1)[0].strip().lower()
    if kind.endswith("/*"):
        return wanted.startswith(kind[:-1])
    return wanted == kind


def accepts(kinds: Sequence[str], name: str, media_type: str) -> bool:
    """Whether any of ``kinds`` takes a file; any file when there are none."""
    return not kinds or any(kind_takes(kind, name, media_type) for kind in kinds)


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


def kind_of(
    app: AgentSpec, name: str, media_type: str
) -> Optional[AgentUploadKindSpec]:
    """The first kind of what it takes (`uploads_of`) that takes a file, or None."""
    uploads = uploads_of(app)
    if uploads is None:
        return None
    return next(
        (kind for kind in uploads.kinds if kind_takes(kind.type, name, media_type)),
        None,
    )


def page_asks(app: AgentSpec) -> List[Tuple[Tuple[str, ...], float]]:
    """What the File upload blocks of its page take: each one's kinds and largest size."""
    surface = app.interface.surface
    asked: List[Tuple[Tuple[str, ...], float]] = []
    for component in surface.components if surface else []:
        if component.get("component") != FILE_UPLOAD:
            continue
        accept = component.get("accept") or []
        kinds = tuple(str(kind) for kind in accept) if isinstance(accept, list) else ()
        largest = component.get("max_mb")
        asked.append(
            (
                kinds,
                float(largest)
                if isinstance(largest, (int, float)) and not isinstance(largest, bool)
                else FILE_UPLOAD_MAX_MB,
            )
        )
    return asked


def unasked_refused(app: AgentSpec, files: Sequence[Any]) -> Optional[str]:
    """Why files sent without being asked are refused, in a sentence; None
    when what it takes (`uploads_of`) takes every one of them.

    ``files`` are `UploadedFile` s: a ``name``, a ``media_type`` and a
    ``content``.
    """
    if not files:
        return None
    uploads = uploads_of(app)
    if uploads is None:
        return (
            f"{app.name} takes no file sent with a message: its page asks for "
            "the files it takes."
        )
    if len(files) > uploads.max_files:
        return (
            f"{len(files)} files were sent at once: {app.name} takes at most "
            f"{uploads.max_files}."
        )
    for file in files:
        kind = kind_of(app, file.name, file.media_type)
        if kind is None:
            taken = ", ".join(kind.type for kind in uploads.kinds)
            return (
                f"{file.name} is not a kind of file {app.name} takes: it takes {taken}."
            )
        if len(file.content) > kind.max_mb * 1024 * 1024:
            return (
                f"{file.name} is {_megabytes(len(file.content))}: {app.name} takes "
                f"{kind.type} of at most {kind.max_mb:g} MB."
            )
    return total_refused([len(file.content) for file in files])


def total_refused(sizes: Sequence[int]) -> Optional[str]:
    """Why files sent at once are refused for their weight together, or None."""
    total = sum(sizes)
    if total > MAX_TOTAL_MB * 1024 * 1024:
        return (
            f"The files sent at once are {_megabytes(total)} together: "
            f"at most {MAX_TOTAL_MB:g} MB go with one message."
        )
    return None


def page_refused(app: AgentSpec, files: Sequence[Any]) -> Optional[str]:
    """Why files sent with a block's action are refused, in a sentence; None
    when a File upload block of its page takes each of them.

    An agent whose page has no File upload asks for no file there:
    what is sent with an action is then held to ``interface.uploads``, as a
    file sent without being asked.
    """
    if not files:
        return None
    asked = page_asks(app)
    if not asked:
        return unasked_refused(app, files)
    for file in files:
        fits = [
            largest
            for kinds, largest in asked
            if accepts(kinds, file.name, file.media_type)
        ]
        if not fits:
            taken = ", ".join(
                sorted({kind for kinds, _ in asked for kind in kinds}) or ["any file"]
            )
            return f"{file.name} is not a kind of file {app.name}'s page asks for: it asks for {taken}."
        largest = max(fits)
        if len(file.content) > largest * 1024 * 1024:
            return (
                f"{file.name} is {_megabytes(len(file.content))}: {app.name}'s page "
                f"takes files of at most {largest:g} MB."
            )
    return None


def given_refused(app: AgentSpec, files: Sequence[Any]) -> Optional[str]:
    """Why files given with a run are refused, in a sentence; None when its
    page's File upload asks for each of them, or ``interface.uploads`` takes
    them.

    A page's block sends its files with a message, as the composer does:
    what its page asks for is said first.
    """
    refused = page_refused(app, files)
    if refused is None or unasked_refused(app, files) is None:
        return None
    return refused


#: What a model is given whole, when the agent has no computer to read it in.
SEEN_KINDS: Tuple[str, ...] = ("image/*", "audio/*", "application/pdf")


def seen_whole(media_type: str) -> bool:
    """Whether a file goes to the model as it is — an image, a recording, a PDF."""
    return any(kind_takes(kind, "", media_type) for kind in SEEN_KINDS)


def media_part(media_type: str, data: str) -> Mapping[str, Any]:
    """A file as AG-UI's user message carries it whole (``data`` in base64).

    An image, a recording or a video is its own kind of part, anything else a
    document, its bytes inline: the typed parts of ag-ui-protocol 0.1.15 and
    later. Its 1.0 refuses the older ``binary`` part, and pydantic-ai then
    drops it, so the model would never see the file.
    """
    kind = media_type.split("/", 1)[0]
    return {
        "type": kind if kind in ("image", "audio", "video") else "document",
        "source": {"type": "data", "value": data, "mimeType": media_type},
    }


#: The AG-UI parts a user message carries a file in, and what each takes.
INLINE_PARTS: Mapping[str, Tuple[str, ...]] = {
    "image": ("image/*",),
    "audio": ("audio/*",),
    "document": ("application/pdf",),
}


def _binary_source(part: Mapping[str, Any]) -> Tuple[Dict[str, Any], str]:
    """An AG-UI ``binary`` part as the media parts say it: its source, and
    the kind its media type makes it (``image``, ``audio``, ``document``).
    """
    media_type = str(part.get("mimeType") or "")
    kind = next(
        (
            name
            for name, taken in INLINE_PARTS.items()
            if accepts(taken, "", media_type)
        ),
        "binary",
    )
    data = part.get("data")
    url = part.get("url")
    if isinstance(data, str) and data:
        return {"type": "data", "value": data, "mimeType": media_type}, kind
    if isinstance(url, str) and url.startswith("data:") and "," in url:
        return {
            "type": "data",
            "value": url.split(",", 1)[1],
            "mimeType": media_type,
        }, kind
    if isinstance(url, str) and url:
        return {"type": "url", "value": url, "mimeType": media_type}, kind
    return {"mimeType": media_type}, kind


def inline_refused(messages: Any) -> Optional[str]:
    """Why the files a chat put in its last user message are refused, in a
    sentence; None when every one is taken.

    A chat speaking to a runtime's agent over AG-UI with no session puts
    the files attached in the composer in the message itself
    (`media_part`; a text file as text): an image, a recording or a PDF,
    its bytes inline (or a URL its model's provider fetches): `MAX_FILE_MB` each and `MAX_TOTAL_MB` together at
    most, `MAX_FILES` at once — the ceilings; the chat holds the files to what
    the agent takes before they are sent. AG-UI's ``binary`` part is read the
    same way, by its ``mimeType``. Any other part — a video, a document that
    is not a PDF — is refused rather than dropped:
    pydantic-ai would drop it, and the model never see it.
    """
    if not isinstance(messages, list):
        return None
    last = next(
        (
            message
            for message in reversed(messages)
            if isinstance(message, Mapping) and message.get("role") == "user"
        ),
        None,
    )
    content = last.get("content") if last else None
    if not isinstance(content, list):
        return None
    sizes: List[int] = []
    for index, part in enumerate(content):
        if not isinstance(part, Mapping) or part.get("type") == "text":
            continue
        kind = str(part.get("type") or "")
        source = part.get("source")
        if kind == "binary":
            # AG-UI's own file part: its type in `mimeType`, its bytes in
            # `data` or at `url` (a `data:` URL carries them too).
            source, kind = _binary_source(part)
        media_type = (
            str(source.get("mimeType") or "") if isinstance(source, Mapping) else ""
        )
        named = f"Part {index + 1} ({media_type or kind or 'unnamed'})"
        taken = INLINE_PARTS.get(kind)
        if taken is None:
            return (
                f"{named} is not a file an agent is given: it takes images, "
                "recordings and PDFs, and text files as text."
            )
        if not accepts(taken, "", media_type):
            return f"{named} is not a {kind} an agent is given: it takes {', '.join(taken)}."
        if isinstance(source, Mapping) and source.get("type") == "url":
            # Fetched by its model's provider, not carried: nothing to weigh.
            continue
        if not isinstance(source, Mapping) or source.get("type") != "data":
            return f"{named} carries no data: a file goes in the message as base64."
        data = source.get("value")
        if not isinstance(data, str):
            return f"{named} carries no data: a file goes in the message as base64."
        size = len(data) * 3 // 4
        sizes.append(size)
        if size > MAX_FILE_MB * 1024 * 1024:
            return (
                f"{named} is {_megabytes(size)}: a file is {MAX_FILE_MB:g} MB at most."
            )
    if len(sizes) > MAX_FILES:
        return (
            f"{len(sizes)} files were sent at once: an agent takes at most {MAX_FILES}."
        )
    return total_refused(sizes)
