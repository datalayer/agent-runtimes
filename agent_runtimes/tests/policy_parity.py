# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What `/policy` says of each agent of `policy_parity.json`, in the shape both sides write.

The Studio's Policy page works out the same view from the same agents, in
TypeScript (`components/policy/policyViewModel`). Each side checks its own
view against the one the file holds: when one says something else, its test
fails. Written again, after a change meant on both sides, with::

    python -m agent_runtimes.tests.policy_parity
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping

from agent_runtimes.commands.policy_view import Readers, may_remove, policy_of

PARITY = Path(__file__).with_name("policy_parity.json")


def cases() -> List[Dict[str, Any]]:
    """The agents both sides say the policy of, each with the view expected."""
    return list(json.loads(PARITY.read_text())["cases"])


def readers_of(case: Mapping[str, Any]) -> Readers:
    """The readers of one agent: what the file holds, and nothing called."""
    agent = case["agent"]
    levels = {(one["scope"], one["uid"]): one for one in case["levels"]}

    def layer(scope: str, uid: str) -> Any:
        held = levels.get((scope, uid)) or {}
        if held.get("hidden"):
            return None, 0, "Not yours to read"
        rules = held.get("rules")
        return rules or {}, 1 if rules is not None else 0, ""

    return Readers(
        agent=lambda uid: {
            "uid": uid,
            "name": agent["name"],
            "access": agent["access"],
            "launch": {"billing_entity": agent["runsAs"]},
        },
        definition=lambda uid: {"spec": case["spec"], "state": {}},
        people=lambda: None,
        layer=layer,
        inventory=lambda: {"items": []},
        spaces=lambda: case["spaces"],
        approvals=lambda uid: [],
        waiting=lambda: [],
    )


def view_of(case: Mapping[str, Any]) -> Dict[str, Any]:
    """What the terminal says of one agent, in the shape both sides write.

    Parameters
    ----------
    case : Mapping
        One agent of the file: ``agent``, ``spec``, ``spaces`` and ``levels``.

    Returns
    -------
    dict
        ``runsAs``, ``summary``, ``behaviours``, ``reach``, ``permissions``,
        ``levels`` and ``rules``, in words.
    """
    read = readers_of(case)
    uid = case["agent"]["uid"]
    view = policy_of(uid, read=read)
    said: Dict[str, Any] = {
        "runsAs": view["runsAs"]["says"],
        "summary": view["summary"],
        "behaviours": {
            group: [
                {"says": item["says"], "note": item["note"], "from": item["from"]}
                for item in items
            ]
            for group, items in view["behaviours"].items()
        },
        "reach": {
            "connections": view["reach"]["connections"],
            "spaces": view["reach"]["spaces"],
            "computer": view["reach"]["computer"],
            "company": view["reach"]["company"],
        },
        "permissions": [
            {
                "says": line["says"],
                "detail": line["detail"],
                # What this person may take away.
                "removes": line["removes"] if may_remove(view, line) else "",
            }
            for line in view["permissions"]
            if not line["inRules"]
        ],
        "levels": [
            {
                "label": "" if level["label"] == level["name"] else level["label"],
                "name": level["name"],
                "state": level["stateWord"],
                "says": level["says"],
            }
            for level in view["levels"]
        ],
        "details": [
            {
                "rules": [
                    {key: rule[key] for key in ("name", "decides", "covers", "reason")}
                    for rule in level["detail"]["rules"]
                ],
                **{
                    key: level["detail"][key]
                    for key in (
                        "denied",
                        "asked",
                        "only",
                        "says",
                        "limits",
                        "fetch",
                        "servers",
                    )
                },
            }
            for level in view["levels"]
            if level["detail"] is not None
        ],
        "rules": [
            {key: row[key] for key in ("action", "covers", "says", "means")}
            for row in view["rules"]
        ],
    }
    return said


def main() -> None:
    """Write the view expected of each agent again."""
    held = json.loads(PARITY.read_text())
    for case in held["cases"]:
        case["view"] = view_of(case)
    PARITY.write_text(json.dumps(held, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
