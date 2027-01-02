# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Deployments, from the terminal.

The same deployments the Studio's Deploy tab keeps. An agent is an Operator's
`Agent` object, reached through Runtimes (`/api/runtimes/v1/agents`): its name,
its launch choices (who it runs as among them, said once when it is made), its
draft definition, the versions cut from it and its sharing. Where it is
deployed is kept by ai-agents (`/api/ai-agents/v1/agents/deployments`): the
version it runs, its address, whether it is always on and its spend limit. A
deployment points at one version; deploying moves the pointer, and cuts the
draft as that version first when it never was; a hosted deployment has its
address on the main site, `/agents/<slug>`.

And a session of a deployment that nobody opened: woken by one of its
schedules, the scheduler launches a runtime, creates the
deployment's agent on it with `session_payload` — what ai-agents answers it
with — and opens a session of it with `start_session`, on the session API,
said to be woken: the handler the agent's code declared for that
schedule runs, or its agent is asked the trigger's prompt.

And an always-on agent's runtime: a live deployment its owner
keeps always on has one runtime of its own, launched as its owner, whose
agent is made from the deployment record every time that runtime starts —
`deployment_runtime_payload`, created with `create_agent` — so that a visitor waits for
the answer and never for the start.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, List, Mapping, Optional
from urllib.parse import quote

import httpx

from agent_runtimes.sessions.refused import REFUSED

#: How a slug is written, one DNS label: lower-case letters, digits and hyphens, at most 63.
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


class DeployRefused(RuntimeError):
    """What stands in the way of a deployment, in a sentence."""


@dataclass(frozen=True)
class Deployment:
    uid: str
    agentspec_uid: str
    version: int
    target: str = "hosted"
    state: str = "live"
    slug: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class StoredApp:
    uid: str
    name: str
    #: The version its draft is: what a deploy runs unless told otherwise.
    version: int
    #: The last version cut, 0 when none is: `version`, or the one before it
    #: when the draft was saved since and is not cut yet.
    cut: int = 0
    #: The Operator's view of it, whole: its launch choices, its sharing, its phase.
    view: Mapping[str, Any] = field(default_factory=dict)


def deployment_path(slug: str) -> str:
    return f"/agents/{quote(slug, safe='')}"


def held_by_its_tests(refused: Exception) -> bool:
    """Whether a deployment was refused for want of its tests: a version able to send or
    write goes live only once the safety set held on that exact version.
    """
    said = str(refused)
    return bool(re.search(r"Version \d+ is not deployed: ", said)) and "test" in said


def slug_of(name: str) -> str:
    """An address from a name, as the Studio proposes one."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:63].strip("-")


def slug_problem(slug: str, taken: list[Deployment], own: str = "") -> str:
    """What is wrong with an address, as far as the caller's own tell."""
    if not slug:
        return "Choose the address it is reached at."
    if not SLUG.match(slug):
        return "An address is lower-case letters, digits and hyphens, at most 63."
    if any(d.slug == slug and d.uid != own for d in taken):
        return f"“{slug}” is already the address of another of your agents."
    return ""


def deployment_of(raw: Any) -> Deployment:
    """A deployment as ai-agents answers with it."""
    data = raw if isinstance(raw, dict) else {}
    try:
        version = max(1, int(data.get("version") or 1))
    except (TypeError, ValueError):
        version = 1
    return Deployment(
        uid=str(data.get("uid") or ""),
        agentspec_uid=str(data.get("agent_uid") or ""),
        version=version,
        target="embedded" if data.get("target") == "embedded" else "hosted",
        state="paused" if data.get("state") == "paused" else "live",
        slug=str(data.get("slug") or ""),
        updated_at=str(data.get("updated_at") or ""),
    )


def stored_app_of(view: Mapping[str, Any]) -> StoredApp:
    """An agent as the Operator answers it: its name, and the version its draft is.

    The draft is the last version cut when their hashes are the same, else the
    one after it, which is cut when it is deployed (`Deployments.ensure_version`).
    """
    definition = view.get("definition") or {}
    versions = sorted(
        (v for v in definition.get("versions") or [] if isinstance(v, Mapping)),
        key=lambda v: int(v.get("number") or 0),
    )
    cut = int(versions[-1].get("number") or 0) if versions else 0
    same = bool(versions) and versions[-1].get("hash") == definition.get("draft_hash")
    return StoredApp(
        uid=str(view.get("uid") or ""),
        name=str(view.get("name") or ""),
        version=cut if same else cut + 1,
        cut=cut,
        view=view,
    )


class Deployments:
    """The caller's agents, the Operator's, and their deployments on ai-agents."""

    def __init__(
        self,
        spacer_url: str,
        token: str,
        client: Optional[httpx.Client] = None,
        ai_agents_url: str = "",
        runtimes_url: str = "",
    ):
        self.base = f"{spacer_url.rstrip('/')}/api/spacer/v1"
        self.agents = f"{(ai_agents_url or spacer_url).rstrip('/')}/api/ai-agents/v1/agents/deployments"
        self.objects = (
            f"{(runtimes_url or spacer_url).rstrip('/')}/api/runtimes/v1/agents"
        )
        self.http = client or httpx.Client(
            headers={"Authorization": f"Bearer {token}"}, timeout=30.0
        )

    def _answer(self, response: httpx.Response, failure: str) -> dict[str, Any]:
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.status_code >= 300 or body.get("success") is False:
            said = body.get("detail") or body.get("message") or response.status_code
            raise DeployRefused(f"{failure}: {said}")
        return body

    def app(self, uid: str) -> StoredApp:
        """Read one agent (`GET /api/runtimes/v1/agents/{uid}`)."""
        at = f"{self.objects}/{quote(uid, safe='')}"
        app = self._app_of(self.http.get(at))
        if app.cut and app.version != app.cut:
            body = self._answer(
                self.http.get(f"{at}/definition"), "The agent could not be read"
            )
            return self._as_cut(app, body.get("definition") or {})
        return app

    def _app_of(self, answered: httpx.Response) -> StoredApp:
        body = self._answer(answered, "The agent could not be read")
        return stored_app_of(body.get("agent") or {})

    def _as_cut(self, app: StoredApp, draft: Mapping[str, Any]) -> StoredApp:
        """The agent at the version its draft is, its draft read.

        A run of its tests is kept beside its spec, in its draft: the draft is
        another version only when what it defines changed.
        """
        if not app.cut or app.version == app.cut:
            return app
        body = self._answer(
            self.http.get(
                f"{self.objects}/{quote(app.uid, safe='')}/versions/{app.cut}"
            ),
            "The agent could not be read",
        )
        cut = body.get("definition") or {}
        if all(draft.get(key) == cut.get(key) for key in ("spec", "source", "code")):
            return replace(app, version=app.cut)
        return app

    def ensure_version(self, app: Any, version: int, reason: str = "shipped") -> None:
        """Cut the draft as ``version`` when it never was: what runs or is tested is a version kept.

        ``app`` is the agent as it was read (`StoredApp`, or the store's
        `AgentItem`), ``reason`` is ``shipped`` or ``tested``.

        Raises
        ------
        DeployRefused
            When the version cut is another: the draft was cut meanwhile.
        """
        if version <= app.cut:
            return
        body = self._answer(
            self.http.post(
                f"{self.objects}/{quote(app.uid, safe='')}/versions",
                json={"reason": reason},
            ),
            "The version could not be cut",
        )
        number = int((body.get("version") or {}).get("number") or 0)
        if number != version:
            raise DeployRefused(
                f"{app.name} was cut as version {number} meanwhile, not {version}: deploy it again."
            )

    def list(self, agentspec_uid: str = "") -> List[Deployment]:
        return [deployment_of(raw) for raw in self.records(agentspec_uid)]

    def records(self, agent_uid: str = "") -> List[dict[str, Any]]:
        """The caller's deployments, whole as ai-agents answers them; one agent's alone when named."""
        params = {"agent_uid": agent_uid} if agent_uid else None
        body = self._answer(
            self.http.get(self.agents, params=params),
            "The deployments could not be listed",
        )
        return [d for d in body.get("deployments") or [] if isinstance(d, dict)]

    def sharing(
        self, uid: str, sharing: Optional[Mapping[str, Any]] = None
    ) -> dict[str, Any]:
        """Who may reach a deployment's agent, ``{sharing, audience, running}``: read, or said whole.

        ai-agents writes it on the Operator's agent, the one place it is kept
        (``GET|PUT …/deployments/{uid}/sharing``), with what follows from it.
        """
        url = f"{self.agents}/{quote(uid, safe='')}/sharing"
        if sharing is None:
            return self._answer(self.http.get(url), "The sharing could not be read")
        return self._answer(
            self.http.put(url, json=dict(sharing)), "The sharing could not be saved"
        )

    def create(self, app: StoredApp, version: int, slug: str) -> Deployment:
        body = self._answer(
            self.http.post(
                self.agents,
                json={
                    "agent_uid": app.uid,
                    "agentspec_name": app.name,
                    "version": version,
                    "target": "hosted",
                    "slug": slug,
                },
            ),
            "The agent could not be deployed",
        )
        return deployment_of(body.get("deployment"))

    def update(self, deployment: Deployment) -> Deployment:
        body = self._answer(
            self.http.patch(
                f"{self.agents}/{quote(deployment.uid, safe='')}",
                json={"version": deployment.version, "state": deployment.state},
            ),
            "The deployment could not be changed",
        )
        return deployment_of(body.get("deployment"))

    def change(self, uid: str, **changes: Any) -> dict[str, Any]:
        """Change what a deployment is beside its version — who may open it,
        always on and its spend limit, served over A2A at its stable
        address and open there to visitors — as ai-agents
        answers it, whole.
        """
        body = self._answer(
            self.http.patch(
                f"{self.agents}/{quote(uid, safe='')}",
                json={
                    key: value for key, value in changes.items() if value is not None
                },
            ),
            "The deployment could not be changed",
        )
        return dict(body.get("deployment") or {})

    def always_on(self, uid: str) -> dict[str, Any]:
        """What an always-on agent says now: its computer, its
        limit, and where it answers over A2A (`a2a.url`).
        """
        return self._answer(
            self.http.get(f"{self.agents}/{quote(uid, safe='')}/always-on"),
            "Whether the deployment is always on could not be read",
        )

    def address(self, slug: str) -> dict[str, Any]:
        """Whether an address can be had, as ai-agents says it: ``available``,
        ``taken`` (somebody or something has it: another agent, a page of the
        Apps, a person's own agent) and ``problem``, its sentence when not.

        Read only (``GET …/deployments/slugs/{slug}``), as the Deploy field asks
        it while its address is typed.
        """
        body = self._answer(
            self.http.get(f"{self.agents}/slugs/{quote(slug, safe='')}"),
            "Whether the address is free could not be read",
        )
        return {
            "slug": slug,
            "available": bool(body.get("available")),
            "taken": bool(body.get("taken")),
            "problem": str(body.get("problem") or ""),
        }

    def delete(self, uid: str) -> None:
        self._answer(
            self.http.delete(f"{self.agents}/{quote(uid, safe='')}"),
            "The deployment could not be taken down",
        )


def deploy(
    deployments: Deployments,
    agentspec_uid: str,
    version: Optional[int] = None,
    slug: Optional[str] = None,
) -> tuple[Deployment, str]:
    """Deploy a version at the agent's hosted address.

    Returns the deployment and what was done, in a word: ``created``,
    ``moved``, ``resumed`` or ``unchanged``.
    """
    app = deployments.app(agentspec_uid)
    target = version or app.version
    if target < 1 or target > app.version:
        raise DeployRefused(
            f"{app.name} has no version {target}; the latest is {app.version}."
        )
    mine = deployments.list()
    hosted = next(
        (d for d in mine if d.agentspec_uid == agentspec_uid and d.target == "hosted"),
        None,
    )
    if hosted is None:
        chosen = slug or slug_of(app.name)
        problem = slug_problem(chosen, mine)
        if problem:
            raise DeployRefused(problem)
        deployments.ensure_version(app, target)
        return deployments.create(app, target, chosen), "created"
    if slug and slug != hosted.slug:
        raise DeployRefused(
            f"{app.name} is already at {deployment_path(hosted.slug)}; "
            "take it down in the Studio to move it."
        )
    if hosted.version == target and hosted.state == "live":
        return hosted, "unchanged"
    done = "moved" if hosted.version != target else "resumed"
    deployments.ensure_version(app, target)
    return deployments.update(replace(hosted, version=target, state="live")), done


# --- a session of a deployment, woken by its trigger ----------------


@dataclass(frozen=True)
class ScheduleTrigger:
    """One of an agent's schedules: where it sits among its triggers,
    when it fires, and what its agent is asked then.
    """

    position: int
    cron: str
    prompt: str
    description: str = ""


def schedule_triggers(spec: Mapping[str, Any]) -> list[ScheduleTrigger]:
    """The schedules an agent spec declares, each known by its position among
    the agent's triggers: a trigger has no name of its own, and the
    position is what the scheduler keeps it under.

    What the agent is asked is the trigger's ``prompt``, or its
    ``description`` when it has no prompt; a schedule with neither is
    refused, since a session woken with nothing to do does nothing.
    """
    found: list[ScheduleTrigger] = []
    for position, trigger in enumerate(spec.get("triggers") or []):
        if not isinstance(trigger, Mapping) or trigger.get("type") != "schedule":
            continue
        cron = str(trigger.get("cron") or "").strip()
        description = str(trigger.get("description") or "").strip()
        prompt = str(trigger.get("prompt") or "").strip() or description
        if not cron:
            raise DeployRefused(
                f"The schedule at trigger {position} says no time: its cron is empty."
            )
        if not prompt:
            raise DeployRefused(
                f"The schedule at trigger {position} ({cron}) asks its agent nothing: give it a prompt."
            )
        found.append(ScheduleTrigger(position, cron, prompt, description))
    return found


@dataclass(frozen=True)
class EventTrigger:
    """One of an agent's events: where it sits among its triggers,
    the event it waits for, and what its agent is asked when it happens
    (*when a message arrives*).
    """

    position: int
    event: str
    prompt: str
    description: str = ""


def event_triggers(spec: Mapping[str, Any]) -> list[EventTrigger]:
    """The events an agent spec waits for, each known by its position among
    the agent's triggers, as a schedule is.

    What the agent is asked is the trigger's ``prompt``, or its
    ``description``; an event with neither is refused, as a schedule is.
    """
    found: list[EventTrigger] = []
    for position, trigger in enumerate(spec.get("triggers") or []):
        if not isinstance(trigger, Mapping) or trigger.get("type") != "event":
            continue
        event = str(trigger.get("event") or "").strip()
        description = str(trigger.get("description") or "").strip()
        prompt = str(trigger.get("prompt") or "").strip() or description
        if not event:
            raise DeployRefused(f"The event at trigger {position} names no event.")
        if not prompt:
            raise DeployRefused(
                f"The event at trigger {position} ({event}) asks its agent nothing: give it a prompt."
            )
        found.append(EventTrigger(position, event, prompt, description))
    return found


#: What an event may say of what happened: ids and times, never words its sender chose.
_EVENT_DETAIL = re.compile(r"^[A-Za-z0-9_.:+@-]{1,200}$")


def event_details(details: Mapping[str, Any]) -> dict[str, str]:
    """What an event says of what happened, checked: ids and times only.

    Refused (`DeployRefused`) when a value is not one: an event's details go
    into the prompt of a session nobody watches, and a sender's words would
    be instructions there. What the session needs of a message, it reads
    with its tools, under its rules.
    """
    checked: dict[str, str] = {}
    for key, value in (details or {}).items():
        if not re.fullmatch(r"[a-z_]{1,40}", str(key)):
            raise DeployRefused(
                f"An event's detail is named in lower case: not {key!r}."
            )
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise DeployRefused(f"The event's {key} is an id or a time.")
        if not _EVENT_DETAIL.match(str(value)):
            raise DeployRefused(f"The event's {key} is an id or a time, not words.")
        checked[str(key)] = str(value)
    return checked


def event_prompt(trigger: EventTrigger, details: Mapping[str, str]) -> str:
    """What a session woken by an event is asked: its trigger's prompt, then what happened."""
    said = ", ".join(f"{key} {value}" for key, value in sorted(details.items()))
    return f"{trigger.prompt}\n\nWhat happened: {trigger.event}" + (
        f" ({said})." if said else "."
    )


def code_carried(code: Optional[Mapping[str, Any]]) -> Optional[dict[str, str]]:
    """The ``app.py`` of the version a deployment runs, ``{file, text}``,
    checked: what `agent specs push` kept in the item (``model.code``), as
    `store.code_of` reads it, and as the runtime reads it from the deployment
    (`GET /agents/deployments/{uid}/code`). ``None`` for a version written as a
    spec. `DeployRefused` for a shape that is not one.
    """
    if code is None:
        return None
    file = code.get("file") if isinstance(code, Mapping) else None
    text = code.get("text") if isinstance(code, Mapping) else None
    if (
        not isinstance(file, str)
        or not file.endswith(".py")
        or "/" in file
        or not isinstance(text, str)
        or not text.strip()
    ):
        raise DeployRefused(
            "A version's code is its app.py: a file name ending in .py and its text."
        )
    return {"file": file, "text": text}


def session_payload(
    spec: Mapping[str, Any],
    *,
    agentspec_uid: str,
    deployment_uid: str,
    version: int,
    woken_by: Mapping[str, Any],
) -> dict[str, Any]:
    """What creates a deployment's agent on a runtime for a session nobody
    opened: the payload the hosted page sends (`AgentRenderer`), over AG-UI —
    the session API's transport, on which `start_session` opens the session
    — with the instance its record is kept under: the deployment, and what
    woke it. Never with code: the runtime reads the version's ``app.py``
    from the deployment as the agent is made, and runs the sessions with it,
    so a ``@app.schedule`` handler runs on a tick.

    The agent is made under the Operator Agent's own uid (``agent_uid``,
    the ``agentspec_uid``): one id names it everywhere, and its sessions are
    addressed ``<agentspec_uid>:<session_uid>``.

    `AgentNotRunnable` when the runtime's own loader refuses the agent spec;
    `DeployRefused` for an agent run by a team, which a woken session
    does not run yet.
    """
    from agent_runtimes.agents.loading import agent_id_of, load_agent

    app = load_agent(spec)
    if not agent_id_of(app):
        raise DeployRefused(
            f"{app.name or app.id} extends no agent of the catalogue: a woken session runs one."
        )
    return {
        "name": app.id,
        "agent_uid": agentspec_uid,
        "description": f"{app.name or app.id}, version {version}, woken by its {woken_by.get('kind') or 'trigger'}",
        "transport": "ag-ui",
        "agent_spec_id": agent_id_of(app),
        "agentspec": dict(spec),
        "enable_codemode": bool(app.permissions.computer.shell),
        **({"model": app.model} if app.model else {}),
        "agentspec_instance": {
            "agentspec_uid": agentspec_uid,
            "deployment_uid": deployment_uid,
            "version": int(version),
            "woken_by": dict(woken_by),
        },
    }


def deployment_runtime_payload(
    spec: Mapping[str, Any],
    *,
    agentspec_uid: str,
    deployment_uid: str,
    version: int,
    organization_uid: str = "",
    spend_limit: float = 0.0,
    runs: str = "on its always-on runtime",
) -> dict[str, Any]:
    """What creates an always-on agent's agent on its own runtime:
    the payload the hosted page sends (`AgentRenderer`'s
    `appDatalayerCreatePayload`) — under the agent's id, over AG-UI,
    with its agent spec and the deployment as its instance — so that the page's
    chat finds the agent it would have made, already there. Never with code:
    the runtime reads the version's ``app.py`` from the deployment.

    `spend_limit` is the deployment's, in credits a day: above zero, it
    travels in the instance, and the runtime holds each session to it as a
    `team` document's `limits.spend` while the platform holds the day.

    `runs` is how its description says where it runs: a runtime launched for
    the deployment makes its agent from this too, whoever launched it.

    The agent is made under the Operator Agent's own uid (``agent_uid``,
    the ``agentspec_uid``): one id names it on the Agent, the Runtime, its
    sessions' addresses (``<agentspec_uid>:<session_uid>``) and its
    runtime's routes. A relaunch that gives back exported sessions names the
    ULID recorded for them in its place.

    `AgentNotRunnable` when the runtime's own loader refuses the agent spec;
    `DeployRefused` for an agent run by a team, which is not kept yet.
    """
    from agent_runtimes.agents.loading import agent_id_of, load_agent

    if spend_limit < 0:
        raise DeployRefused(f"A spend limit of {spend_limit} credits is below zero.")

    app = load_agent(spec)
    if not agent_id_of(app):
        raise DeployRefused(
            f"{app.name or app.id} extends no agent of the catalogue: an always-on runtime runs one."
        )
    return {
        "name": app.id,
        "agent_uid": agentspec_uid,
        "description": f"{app.name or app.id}, version {version}, {runs}",
        "transport": "ag-ui",
        "agent_spec_id": agent_id_of(app),
        "agentspec": dict(spec),
        "enable_codemode": bool(app.permissions.computer.shell),
        **({"model": app.model} if app.model else {}),
        "agentspec_instance": {
            "agentspec_uid": agentspec_uid,
            "deployment_uid": deployment_uid,
            "version": int(version),
            **({"organization_uid": organization_uid} if organization_uid else {}),
            **({"spend_limit": float(spend_limit)} if spend_limit > 0 else {}),
        },
    }


class SessionNotStarted(RuntimeError):
    """Why a woken session could not start on its runtime, in a sentence."""


class ApplicationRefused(SessionNotStarted):
    """
    The runtime answered and refused the agent (400, 422).

    Asking again changes nothing — the agent, not the runtime, is what
    is to change. `reason` is the runtime's own sentence.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(f"The runtime refused the agent: {reason}")
        self.reason = reason


def _refusal_of(response: httpx.Response) -> str:
    """
    The runtime's sentence for a refused agent.

    Its ``detail``, or its ``detail.problems`` joined, else the body as it came.
    """
    try:
        detail = (response.json() or {}).get("detail")
    except ValueError:
        return response.text[:500]
    if isinstance(detail, Mapping) and isinstance(detail.get("problems"), list):
        return " ".join(str(problem) for problem in detail["problems"])[:500]
    return str(detail if detail is not None else response.text)[:500]


def _own_routes_only(response: httpx.Response) -> bool:
    """Whether the runtime said it serves a deployment, and answers its own routes only."""
    from agent_runtimes.agents.principal import OWN_ROUTES_ONLY

    if response.status_code != 404:
        return False
    try:
        said = response.json()
    except ValueError:
        return False
    return isinstance(said, Mapping) and said.get("detail") == OWN_ROUTES_ONLY


def _made_already(
    http: httpx.Client,
    base: str,
    token: str,
    payload: Mapping[str, Any],
    agent: str,
) -> str:
    """The agent a lost answer made, read back on the agent's own route; its id.

    `SessionNotStarted` when the runtime serves another deployment, another
    version of it, or answers that the agent is not there or not the
    caller's: it is not asked again.
    """
    instance = payload.get("agentspec_instance") or {}
    wanted = (
        str(instance.get("deployment_uid") or ""),
        int(instance.get("version") or 0),
    )
    if not wanted[0]:
        raise SessionNotStarted(
            "The runtime already serves a deployment, and this agent serves none."
        )
    try:
        response = http.get(
            f"{base}/api/v1/agents/agents/{quote(agent, safe='')}/deployment",
            headers={"Authorization": f"Bearer {token}"},
        )
    except httpx.HTTPError as error:
        raise SessionNotStarted(
            f"The runtime already serves a deployment, and did not say which: {error}."
        ) from None
    if response.status_code >= 300:
        raise SessionNotStarted(
            "The runtime already serves a deployment, and not this agent's "
            f"({response.status_code}): {_refusal_of(response)}"
        )
    said = response.json() or {}
    served = (str(said.get("deployment_uid") or ""), int(said.get("version") or 0))
    if served != wanted:
        raise SessionNotStarted(
            f"The runtime already serves deployment {served[0]} at version {served[1]}, "
            f"not {wanted[0]} at version {wanted[1]}."
        )
    return agent


def create_agent(
    *,
    ingress: str,
    token: str,
    payload: Mapping[str, Any],
    attempts: int = 12,
    wait_seconds: float = 5.0,
    client: Optional[httpx.Client] = None,
) -> str:
    """Create a deployment's agent on a runtime that was just launched
    (`/api/v1/runtime-agents`); its id.

    The runtime may not answer yet when it has just been launched: creating
    the agent is tried again for ``attempts`` times, ``wait_seconds`` apart.
    An agent already there (409) is the one kept. `ApplicationRefused` when
    the runtime refused the agent (400, 422: not asked again);
    `SessionNotStarted` when the agent could not be created otherwise — the
    runtime never answered.

    Asked again after an answer that was lost, the runtime already serves
    the deployment its agent was made for, and answers ``/api/v1/runtime-agents`` to
    nobody from outside (404, `OWN_ROUTES_ONLY`): which deployment the agent
    serves is then read on the agent's own route
    (`GET /api/v1/agents/agents/{agent}/deployment`, with the same token), and
    the agent is the one made when it serves this payload's deployment, at
    its version. Serving another, or not there, it is not asked again
    (`SessionNotStarted`).
    """
    import time

    from agent_runtimes.client.agent_client import build_agent_runtimes_base_url

    base = build_agent_runtimes_base_url(ingress).rstrip("/")
    if not base:
        raise SessionNotStarted("The runtime has no address to reach it at.")
    http = client or httpx.Client(timeout=60.0)
    fallback = str(payload.get("name") or "").lower().replace(" ", "-")
    last = ""
    try:
        for attempt in range(max(1, attempts)):
            try:
                response = http.post(
                    f"{base}/api/v1/runtime-agents",
                    json=dict(payload),
                    headers={"Authorization": f"Bearer {token}"},
                )
            except httpx.HTTPError as error:
                last = f"the runtime did not answer: {error}"
            else:
                if response.status_code == 409:
                    return fallback
                if _own_routes_only(response):
                    return _made_already(http, base, token, payload, fallback)
                if response.status_code in (400, 422):
                    raise ApplicationRefused(_refusal_of(response))
                if response.status_code < 300:
                    created = response.json() if response.content else {}
                    return str((created or {}).get("id") or fallback)
                last = f"the runtime answered {response.status_code}: {response.text[:200]}"
            if attempt + 1 < attempts:
                time.sleep(wait_seconds)
    finally:
        if client is None:
            http.close()
    raise SessionNotStarted(f"The agent's agent could not be created: {last}.")


def start_session(
    *,
    ingress: str,
    token: str,
    payload: Mapping[str, Any],
    prompt: str,
    timeout: int = 300,
    attempts: int = 12,
    wait_seconds: float = 5.0,
    client: Optional[httpx.Client] = None,
    acting_token: str = "",
) -> dict[str, Any]:
    """Create the deployment's agent on a runtime that was just launched
    (`create_agent`), then open a session of it on the session API
    (`/api/v1/agents/{agent_uid}/sessions`, the hosted page's route), said to
    be woken by what the payload's instance names, with the trigger's prompt
    as its opener.

    On the runtime, an agent written in Python whose code declared the
    schedule at that trigger runs that handler, with the session; any other
    is asked the prompt. Either way the session has nobody present, and only
    reads unless a rule says otherwise.

    A session woken for one person's own source — a message in their
    mailbox — is given that person's token naming the
    agent, ``acting_token``, which the scheduler minted from their
    grant for this one wake: sent with the session request alone, in
    `acting.ACTING_TOKEN_HEADER`, never with the agent's creation, never
    kept here; the runtime refuses the session without it, and runs the
    session's Gmail and gateway servers in the person's name with it.

    Answers the agent's id, the session's uid and its result: ``status``
    ``completed``, ``failed`` or ``waiting`` (it asked somebody something),
    the answer's text, and why it did not complete. `SessionNotStarted` when
    the agent could not be created, or the session was refused — and for a
    payload not made for the session API (one on another transport, from an
    ai-agents on agent-runtimes before 1.3.83, or one nothing woke).
    """
    transport = str(payload.get("transport") or "")
    if transport != "ag-ui":
        raise SessionNotStarted(
            f"The session's agent is made on {transport or 'no transport'}, not AG-UI, "
            "which the session API runs on: ai-agents predates agent-runtimes 1.3.83."
        )
    instance = payload.get("agentspec_instance") or {}
    woken_by = instance.get("woken_by") if isinstance(instance, Mapping) else None
    if not isinstance(woken_by, Mapping) or not woken_by:
        raise SessionNotStarted("The session's payload says nothing woke it.")
    from agent_runtimes.client.agent_client import build_agent_runtimes_base_url

    base = build_agent_runtimes_base_url(ingress).rstrip("/")
    if not base:
        raise SessionNotStarted("The runtime has no address to reach it at.")
    http = client or httpx.Client(timeout=60.0)
    try:
        agent_id = create_agent(
            ingress=ingress,
            token=token,
            payload=payload,
            attempts=attempts,
            wait_seconds=wait_seconds,
            client=http,
        )
        from agent_runtimes.sessions.remote import (
            AgentNotFound,
            agent_uid_at,
            sessions_url,
        )

        try:
            agent_uid = agent_uid_at(
                base,
                agent_id,
                headers={"Authorization": f"Bearer {token}"},
                client=http,
            )
        except AgentNotFound as missing:
            raise SessionNotStarted(str(missing)) from None
        body = {
            "agentspec_uid": str(instance.get("agentspec_uid") or ""),
            "version": int(instance.get("version") or 0),
            "deployment_uid": str(instance.get("deployment_uid") or ""),
            "opener": prompt,
            "woken_by": dict(woken_by),
        }
        from agent_runtimes.agents.acting import ACTING_TOKEN_HEADER

        with http.stream(
            "POST",
            sessions_url(base, agent_uid),
            json=body,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "text/event-stream",
                **({ACTING_TOKEN_HEADER: acting_token} if acting_token else {}),
            },
            timeout=httpx.Timeout(float(timeout), connect=30.0),
        ) as response:
            if response.status_code >= 300:
                said = response.read().decode("utf-8", errors="replace")
                raise SessionNotStarted(
                    f"The runtime refused the session ({response.status_code}): {said[:500]}"
                )
            session_uid, result = session_result(response.iter_lines())
    except httpx.HTTPError as error:
        raise SessionNotStarted(f"The session's stream broke: {error}") from None
    finally:
        if client is None:
            http.close()
    return {"agent_id": agent_id, "session_uid": session_uid, "result": result}


#: Why a session's stream that ended before its run did is a failure.
UNFINISHED = "The session's stream ended before its run finished."


def session_result(lines: Iterable[str]) -> tuple[str, dict[str, Any]]:
    """What a woken session's stream amounts to: its uid, and its result.

    The stream is the session API's AG-UI events, as server-sent events. Its
    result is ``completed`` when its run finished, ``refused`` with the
    sentence that says so when a person, a rule, or nobody answering in time
    refused what it was about to do, ``failed`` with the error the stream
    said — or when it ended before its run did — and ``waiting`` when it
    asked somebody something: nobody is present to answer.
    """
    uid = ""
    text: list[str] = []
    error = ""
    stopped = "failed"
    asked = ""
    finished = False
    for line in lines:
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[len("data:") :].strip())
        except ValueError:
            continue
        if not isinstance(event, Mapping):
            continue
        kind = event.get("type")
        if kind == "CUSTOM" and event.get("name") == "agent.session" and not uid:
            uid = str((event.get("value") or {}).get("uid") or "")
        elif kind == "RUN_FINISHED" and isinstance(event.get("result"), Mapping):
            # A run that ended on a question says it in its result.
            asking = event["result"].get("asking")
            if isinstance(asking, Mapping):
                asked = str(asking.get("prompt") or "a question")
            finished = True
        elif kind == "TEXT_MESSAGE_CONTENT":
            text.append(str(event.get("delta") or ""))
        elif kind == "RUN_ERROR":
            error = str(event.get("message") or "The run failed.")
            if event.get("code") == REFUSED:
                stopped = REFUSED
        elif kind == "RUN_FINISHED":
            finished = True
    output = {"text": "".join(text)}
    if error:
        return uid, {"status": stopped, "output": output, "failure_cause": error}
    if asked:
        return uid, {
            "status": "waiting",
            "output": output,
            "failure_cause": f"It asked {asked!r}, and nobody is present to answer.",
        }
    if not finished:
        return uid, {
            "status": "failed",
            "output": output,
            "failure_cause": UNFINISHED,
        }
    return uid, {"status": "completed", "output": output}
