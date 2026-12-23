# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent works under the contexts of whom it is billed to, handed at launch.

A person's own, a team's over its organization's, an organization's. On the
platform the Operator reads them from IAM as a platform service and its
companion hands them to the runtime by the pod's secret: nobody's token reads
a person's contexts for an agent somebody else opens, or nobody does.

Launch the tests:

```
$ pytest agent_runtimes/tests/test_apps_frames_owner.py -v
```
"""

from __future__ import annotations

from typing import Any, Iterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent_runtimes.agents import frames, principal
from agent_runtimes.agents.callers import POD_SECRET_HEADER
from agent_runtimes.agents.frames import (
    NO_ORGANIZATION,
    FramesUnread,
    OrganizationFrames,
    frames_instructions,
    frames_left_out,
    frames_problems,
    handed_frames,
    keep_handed_frames,
    read_organization_frames,
    read_owner_frames,
)
from agent_runtimes.agents.loading import AgentNotRunnable
from agent_runtimes.app import create_app

VERSION = {
    "rules": ["Say the quarter of every figure."],
    "terminology": {"ARR": "What recurs in a year."},
    "style": ["Three sentences at most."],
}
OWN = {
    "name": "House style",
    "description": "How we write.",
    "rules": ["Sign every answer."],
    "terminology": {},
    "style": ["Warm."],
}
TEAM_OWN = {**OWN, "name": "Desk style", "rules": ["Sign every answer Desk."]}

POD = ("127.0.0.1", 50000)
OUTSIDE = ("203.0.113.9", 50000)
SECRET = "the-pods-secret"
SAID = {POD_SECRET_HEADER: SECRET}
URL = "/api/v1/agents/contexts"

PERSON = {
    "owner": {"kind": "user", "uid": "01USER"},
    "frames": {"org-mine": OWN},
    "disabled": {},
}


@pytest.fixture(autouse=True)
def clean() -> Iterator[None]:
    frames.forget_handed_frames()
    principal.forget_runtime_proof()
    yield
    frames.forget_handed_frames()
    principal.forget_runtime_proof()


def _iam(monkeypatch: pytest.MonkeyPatch, answers: dict[str, Any]) -> list:
    asked: list = []

    def get(url: str, headers: dict, timeout: float) -> httpx.Response:
        asked.append((url, headers))
        for part, (status, body) in answers.items():
            if part in url:
                return httpx.Response(status, json=body)
        return httpx.Response(404, json={})

    monkeypatch.setattr(httpx, "get", get)
    return asked


class TestReadByOwner:
    def test_a_persons_own_at_the_persons_route(self, monkeypatch):
        asked = _iam(
            monkeypatch,
            {"/users/01USER/": (200, {"frames": {"org-mine": OWN}, "disabled": {}})},
        )
        read = read_owner_frames("user", "01USER", iam_url="https://iam/", token="t")
        assert read == OrganizationFrames(
            None, {"org-mine": OWN}, frozenset(), "user", "01USER"
        )
        assert read.kind == "user" and read.own == ["org-mine"]
        assert asked == [
            (
                "https://iam/api/iam/v1/users/01USER/frames",
                {"Authorization": "Bearer t"},
            )
        ]

    def test_a_teams_over_its_organizations(self, monkeypatch):
        asked = _iam(
            monkeypatch,
            {
                "/teams/01TEAM/": (
                    200,
                    {
                        "frames": {"org-desk": TEAM_OWN, "board-reporting": VERSION},
                        "disabled": {"datalayer": {}},
                    },
                ),
                "/organizations/01ORG/": (
                    200,
                    {
                        "frames": {
                            "org-house": OWN,
                            "board-reporting": {
                                **VERSION,
                                "rules": ["The organization's."],
                            },
                        }
                    },
                ),
            },
        )
        read = read_owner_frames(
            "team", "01TEAM", iam_url="https://iam", token="t", organization_uid="01ORG"
        )
        assert sorted(read.versions) == ["board-reporting", "org-desk", "org-house"]
        assert read.versions["board-reporting"]["rules"] == VERSION["rules"]
        assert read.disabled == frozenset({"datalayer"})
        assert (read.kind, read.owner_uid, read.organization_uid) == (
            "team",
            "01TEAM",
            "01ORG",
        )
        assert [url for url, _ in asked] == [
            "https://iam/api/iam/v1/teams/01TEAM/frames",
            "https://iam/api/iam/v1/organizations/01ORG/frames",
        ]

    def test_an_organizations_as_it_always_was(self, monkeypatch):
        _iam(
            monkeypatch,
            {"/organizations/01ORG/": (200, {"frames": {"org-house": OWN}})},
        )
        read = read_owner_frames(
            "organization", "01ORG", iam_url="https://iam", token="t"
        )
        assert read == OrganizationFrames("01ORG", {"org-house": OWN})
        assert read.kind == "organization"
        assert read == read_organization_frames(
            "01ORG", iam_url="https://iam", token="t"
        )

    def test_somebody_elses_token_reads_no_persons_contexts(self, monkeypatch):
        _iam(monkeypatch, {"/users/01USER/": (403, {"detail": "that person only"})})
        with pytest.raises(
            FramesUnread,
            match="The contexts of the person 01USER were not read: IAM answered 403",
        ):
            read_owner_frames(
                "user", "01USER", iam_url="https://iam", token="a-collaborators"
            )

    def test_what_cannot_be_read_is_said(self, monkeypatch):
        asked = _iam(monkeypatch, {"/teams/01TEAM/": (200, {"frames": {}})})
        with pytest.raises(FramesUnread, match="nobody signed in"):
            read_owner_frames("user", "01USER", iam_url="https://iam", token=None)
        with pytest.raises(FramesUnread, match="the team's organization was not said"):
            read_owner_frames("team", "01TEAM", iam_url="https://iam", token="t")
        with pytest.raises(
            FramesUnread, match="of team 01TEAM were not read: IAM answered 404"
        ):
            read_owner_frames(
                "team",
                "01TEAM",
                iam_url="https://iam",
                token="t",
                organization_uid="01GONE",
            )
        with pytest.raises(ValueError, match="keeps no contexts"):
            read_owner_frames("space", "x", iam_url="https://iam", token="t")
        assert len(asked) == 2


class TestTheSentences:
    def test_a_persons_agent_is_told_its_owners_own(self):
        mine = OrganizationFrames(
            None, {"org-mine": OWN}, frozenset(), "user", "01USER"
        )
        told = frames_instructions(["org-mine"], mine)
        assert "House style — owned by the person you work for" in told
        assert "organization" not in told.lower()

    def test_a_teams_agent_is_told_its_teams(self):
        desk = OrganizationFrames(
            "01ORG", {"org-desk": TEAM_OWN}, frozenset(), "team", "01TEAM"
        )
        assert "Desk style — owned by your team" in frames_instructions(
            ["org-desk"], desk
        )

    def test_what_its_owner_does_not_have_names_no_organization_for_a_person(self):
        mine = OrganizationFrames(None, {}, frozenset(), "user", "01USER")
        assert frames_problems(["org-gone"], mine) == [
            "Its owner has no context named 'org-gone'."
        ]
        with pytest.raises(
            AgentNotRunnable, match="Its owner has no context named 'org-gone'"
        ):
            frames_instructions(["org-gone"], mine)

    def test_nor_only_the_organization_for_a_team(self):
        desk = OrganizationFrames("01ORG", {}, frozenset(), "team", "01TEAM")
        assert frames_problems(["org-gone"], desk) == [
            "Neither its team nor its team's organization has a context named 'org-gone'."
        ]

    def test_an_organizations_keeps_its_sentence(self):
        acme = OrganizationFrames("01ORG", {})
        assert frames_problems(["org-gone"], acme) == [
            "Its organization has no context named 'org-gone'."
        ]

    def test_with_nobody_said_it_says_so(self):
        [problem] = frames_problems(["org-gone"], NO_ORGANIZATION)
        assert "a person's, a team's or an organization's" in problem
        assert "whom the agent is billed to was not said" in problem

    def test_a_person_has_nothing_disabled(self):
        mine = OrganizationFrames(None, {}, frozenset(), "user", "01USER")
        assert frames_left_out(["board-reporting"], mine) == []
        assert "State a risk as plainly as a result" in frames_instructions(
            ["board-reporting"], mine
        )


class TestHanded:
    def test_what_was_handed_is_what_is_read_whoever_asks(self, monkeypatch):
        asked = _iam(monkeypatch, {"/organizations/": (200, {"frames": {}})})
        assert keep_handed_frames(PERSON) == "user"
        # A collaborator's token, an organization said, nobody's token: the owner's, and IAM is not asked.
        for organization_uid, token in (
            ("01OTHER", "a-collaborators"),
            (None, None),
            ("01ORG", None),
        ):
            read = read_organization_frames(
                organization_uid, iam_url="https://iam", token=token
            )
            assert read == OrganizationFrames(
                None, {"org-mine": OWN}, frozenset(), "user", "01USER"
            )
        assert asked == []
        assert "Sign every answer." in frames_instructions(["org-mine"], read)

    def test_a_teams_and_an_organizations_are_kept_with_whose_they_are(self):
        assert (
            keep_handed_frames(
                {
                    "owner": {
                        "kind": "team",
                        "uid": "01TEAM",
                        "organization_uid": "01ORG",
                    },
                    "frames": {"org-desk": TEAM_OWN},
                    "disabled": {"datalayer": {}},
                }
            )
            == "team"
        )
        held = handed_frames()
        assert isinstance(held, OrganizationFrames)
        assert (held.kind, held.owner_uid, held.organization_uid) == (
            "team",
            "01TEAM",
            "01ORG",
        )
        assert held.disabled == frozenset({"datalayer"})
        keep_handed_frames(
            {
                "owner": {"kind": "organization", "uid": "01ORG"},
                "frames": {},
                "disabled": {},
            }
        )
        held = handed_frames()
        assert isinstance(held, OrganizationFrames)
        assert (held.kind, held.organization_uid) == ("organization", "01ORG")

    def test_what_the_operator_could_not_read_stops_an_agent_that_names_a_context(
        self, monkeypatch
    ):
        asked = _iam(monkeypatch, {"/organizations/": (200, {"frames": {}})})
        keep_handed_frames(
            {"owner": {"kind": "user", "uid": "01USER"}, "unread": "IAM answered 503."}
        )
        with pytest.raises(FramesUnread, match="IAM answered 503"):
            read_organization_frames("01ORG", iam_url="https://iam", token="t")
        # Never an organization's, or the catalogue's, in their place.
        assert asked == []

    @pytest.mark.parametrize(
        "contexts",
        [
            {},
            {"owner": {"kind": "space", "uid": "x"}, "frames": {}},
            {"owner": {"kind": "user"}, "frames": {}},
            {"owner": {"kind": "user", "uid": "01USER"}},
            {"owner": {"kind": "user", "uid": "01USER"}, "frames": [], "disabled": {}},
            {
                "owner": {"kind": "user", "uid": "01USER"},
                "frames": {},
                "disabled": ["datalayer"],
            },
        ],
    )
    def test_a_shape_that_is_not_one_keeps_nothing(self, contexts):
        with pytest.raises(ValueError):
            keep_handed_frames(contexts)
        assert handed_frames() is None

    def test_with_nothing_handed_an_organization_is_read_with_the_callers_token(
        self, monkeypatch
    ):
        asked = _iam(
            monkeypatch,
            {"/organizations/01ORG/": (200, {"frames": {"org-house": OWN}})},
        )
        assert (
            read_organization_frames(None, iam_url="https://iam", token="t")
            is NO_ORGANIZATION
        )
        assert read_organization_frames(
            "01ORG", iam_url="https://iam", token="t"
        ).own == ["org-house"]
        assert len(asked) == 1


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


class TestOnlyThePodHandsThem:
    def test_the_companion_hands_them_by_the_pods_secret(self, app):
        principal.give_pod_secret(SECRET)
        answer = TestClient(app, client=POD).put(
            URL, json={"contexts": PERSON}, headers=SAID
        )
        assert answer.status_code == 200, answer.text
        assert answer.json() == {"success": True, "owner": "user"}
        assert "Sign every answer" not in answer.text
        held = handed_frames()
        assert isinstance(held, OrganizationFrames) and held.owner_uid == "01USER"

    def test_a_token_whoevers_hands_none(self, app, monkeypatch):
        """A person's token proves the runtime is theirs, and still hands it no contexts."""
        from agent_runtimes.agents import callers

        principal.give_pod_secret(SECRET)
        token = callers.runtime_token()
        for client in (POD, OUTSIDE):
            answer = TestClient(app, client=client).put(
                URL,
                json={"contexts": PERSON},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert answer.status_code in (401, 403), answer.text
        assert handed_frames() is None

    def test_nor_a_guess_another_address_a_proxy_or_a_page(self, app):
        principal.give_pod_secret(SECRET)
        pod, outside = TestClient(app, client=POD), TestClient(app, client=OUTSIDE)
        refused = [
            pod.put(URL, json={"contexts": PERSON}),
            pod.put(
                URL, json={"contexts": PERSON}, headers={POD_SECRET_HEADER: "a-guess"}
            ),
            outside.put(URL, json={"contexts": PERSON}, headers=SAID),
            pod.put(
                URL,
                json={"contexts": PERSON},
                headers={**SAID, "X-Forwarded-For": "198.51.100.7"},
            ),
            pod.put(
                URL,
                json={"contexts": PERSON},
                headers={**SAID, "Origin": "https://evil.example"},
            ),
        ]
        assert [answer.status_code in (401, 403) for answer in refused] == [True] * 5
        assert handed_frames() is None

    def test_a_runtime_that_holds_no_secret_is_handed_none(self, app):
        """A developer's own machine: the loopback is not the platform."""
        answer = TestClient(app, client=POD).put(
            URL, json={"contexts": PERSON}, headers=SAID
        )
        assert answer.status_code in (401, 403), answer.text
        assert handed_frames() is None

    def test_a_shape_that_is_not_one_is_refused_with_the_reason(self, app):
        principal.give_pod_secret(SECRET)
        answer = TestClient(app, client=POD).put(
            URL,
            json={"contexts": {"owner": {"kind": "space", "uid": "x"}}},
            headers=SAID,
        )
        assert answer.status_code == 422
        assert "owner.kind" in answer.json()["detail"]
        assert handed_frames() is None
