# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent's file, between the platform and a repository.

`pull` writes the agent spec the agent is defined by — the text its builder
wrote, comments included — and `push` saves a file back the way the Studio's
own save does: as the draft of the Operator's `Agent` object
(``/api/runtimes/v1/agents/{uid}/definition``), which is cut as a version,
never changed again, when it is deployed, tested or launched.

An agent written in Python keeps its ``app.py`` in its definition, beside
the agent spec it builds: ``code`` —
``{"file": "app.py", "text": ...}`` — saved by ``push`` of the file,
versioned with the spec, written back by ``pull``, and read by the
Studio, whose Canvas links to its lines.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import quote

import yaml

from agent_runtimes.agents.deployments import (
    Deployments,
    DeployRefused,
)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


#: Who changes an agent's draft: its owner, and whoever its sharing lets update it.
UPDATERS = ("owner", "update")


@dataclass(frozen=True)
class AgentItem:
    uid: str
    name: str
    #: The version its draft is (`deployments.stored_app_of`).
    version: int
    #: Its draft definition, as it was written: ``{spec, source, state, code}``.
    model: dict[str, Any]
    #: The last version cut, 0 when none is.
    cut: int = 0
    #: The hash the platform answers its draft with: what a save names as the one it read.
    said: str = ""
    #: What its sharing lets the caller do: ``owner``, ``update``, ``execute`` or ``view``.
    access: str = ""

    @property
    def owned(self) -> bool:
        """Whether the caller owns it."""
        return self.access == "owner"

    @property
    def updates(self) -> bool:
        """Whether the caller changes its draft, as the Operator accepts it."""
        return self.access in UPDATERS


class AgentStore(Deployments):
    """The caller's agents and their definitions, the Operator's."""

    def item(self, uid: str) -> AgentItem:
        """Read one agent with its draft definition, the two at once."""
        at = f"{self.objects}/{quote(uid, safe='')}"
        with ThreadPoolExecutor(max_workers=2) as pool:
            agent = pool.submit(self.http.get, at)
            definition = pool.submit(self.http.get, f"{at}/definition")
            app = self._app_of(agent.result())
            body = self._answer(
                definition.result(), "The agent's definition could not be read"
            )
        model = body.get("definition")
        app = self._as_cut(app, model if isinstance(model, dict) else {})
        return AgentItem(
            uid=uid,
            name=app.name,
            version=app.version,
            model=model if isinstance(model, dict) else {},
            cut=app.cut,
            said=str(body.get("hash") or ""),
            access=str(app.view.get("access") or ""),
        )

    def save(self, uid: str, model: dict[str, Any], expected: str = "") -> None:
        """Replace the agent's draft definition.

        ``expected`` is the hash of the draft that was read (`AgentItem.said`):
        with it, a draft somebody else saved since is not written over, and the
        platform's sentence is raised (`DeployRefused`).
        """
        self._answer(
            self.http.put(
                f"{self.objects}/{quote(uid, safe='')}/definition",
                json=model,
                **({"params": {"expected_hash": expected}} if expected else {}),
            ),
            "The agent could not be saved",
        )

    def keep_run(self, uid: str, validation: dict[str, Any]) -> None:
        """Keep a run of its tests beside the agent's draft, as the Studio does (``state.validation``).

        The spec is not touched: the version its tests ran on stays its version.
        """
        model = self.item(uid).model
        said = model.get("state")
        state: dict[str, Any] = said if isinstance(said, dict) else {}
        held = state.get("validation")
        kept = {**(held if isinstance(held, dict) else {}), **validation}
        self.save(uid, {**model, "state": {**state, "validation": kept}})


def code_of(model: dict[str, Any]) -> Optional[dict[str, str]]:
    """The ``app.py`` an agent's item keeps, ``{file, text}``, or None."""
    code = model.get("code")
    if (
        isinstance(code, dict)
        and isinstance(code.get("file"), str)
        and isinstance(code.get("text"), str)
        and code["text"].strip()
    ):
        return {"file": code["file"], "text": code["text"]}
    return None


def pull(store: AgentStore, uid: str) -> tuple[str, int, Optional[dict[str, str]]]:
    """The agent's agent spec as its file, the version it is, and its
    ``app.py`` when it is written in Python (``{file, text}``).
    """
    return drafted(store.item(uid))


def drafted(app: AgentItem) -> tuple[str, int, Optional[dict[str, str]]]:
    """What `pull` answers, from an agent already read: its file, its version, its ``app.py``."""
    if not isinstance(app.model.get("spec"), dict):
        raise DeployRefused(f"{app.name} holds no agent spec.")
    code = code_of(app.model)
    source = app.model.get("source")
    if isinstance(source, str) and source.strip():
        return source if source.endswith("\n") else source + "\n", app.version, code
    return (
        yaml.safe_dump(app.model["spec"], sort_keys=False, allow_unicode=True),
        app.version,
        code,
    )


def push(
    store: AgentStore,
    uid: str,
    text: str,
    spec: Optional[dict[str, Any]] = None,
    code: Optional[dict[str, str]] = None,
    expected: Optional[str] = None,
) -> tuple[int, str]:
    """Save a file as the agent's draft. Returns the version it is and what was
    done: ``saved`` (the next version, the last one cut being kept),
    ``rewritten`` (the same version, not cut yet) or ``unchanged``.

    ``expected`` is the hash of the draft the text was made from
    (`AgentItem.said`), when it was read before: the draft read here unsaid.

    ``code`` is the ``app.py`` the text was built from, ``{file, text}``:
    kept beside it. An agent kept with its code is refused a spec without
    one: its code is pushed, not the spec it builds.
    """
    if spec is None:
        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict):
            raise DeployRefused("The file is not an agent.")
        spec = loaded
    app = store.item(uid)
    kept_code = code_of(app.model)
    if kept_code is not None and code is None:
        raise DeployRefused(
            f"{app.name} is written in Python: push its {kept_code['file']}, "
            "which builds this spec."
        )
    if (
        _canonical(spec) == _canonical(app.model.get("spec"))
        and code == kept_code
        and app.model.get("source") == text
    ):
        return app.version, "unchanged"
    version = app.cut + 1
    store.save(
        uid,
        definition_of(text, spec, code, version, app.model.get("state")),
        expected=app.said if expected is None else expected,
    )
    return version, "saved" if version != app.version else "rewritten"


def definition_of(
    text: str,
    spec: dict[str, Any],
    code: Optional[dict[str, str]] = None,
    version: int = 1,
    state: Any = None,
) -> dict[str, Any]:
    """An agent's definition as the platform keeps it: its spec, the text it was
    written as, its ``app.py``, and what the Studio keeps beside them.
    """
    return {
        "spec": spec,
        "source": text,
        "state": {**(state if isinstance(state, dict) else {}), "revision": version},
        **({"code": code} if code is not None else {}),
    }


__all__ = [
    "AgentItem",
    "AgentStore",
    "code_of",
    "definition_of",
    "drafted",
    "pull",
    "push",
]
