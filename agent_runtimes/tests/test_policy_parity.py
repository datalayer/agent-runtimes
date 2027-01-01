# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""`/policy` and the Studio's Policy page say the same of the same agents.

`policy_parity.json` holds agents, their levels and the view both sides are
to say of them; the Studio checks the same file. The words of the page are
compared too, sentence by sentence, when its source is checked out beside.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest

from agent_runtimes.commands import policy_changes, policy_model, policy_view
from agent_runtimes.tests.policy_parity import cases, view_of

#: The Studio's source, in a checkout that has both.
STUDIO = Path(__file__).resolve().parents[4] / "landings" / "datalayer" / "ui" / "src"
#: Where the page's words are written.
WORDS = (
    "components/policy/policyWords.ts",
    "components/policy/policyViewModel.ts",
    "views/studio/apps/appPermissions.ts",
    "views/studio/apps/appRules.ts",
    "views/studio/apps/AppPolicyCard.tsx",
    "views/studio/apps/AppRulesAround.tsx",
    "views/studio/policyLevels.ts",
    "views/studio/layerSettings.ts",
    "views/studio/shieldPolicyForm.ts",
    "views/studio/words/empty.ts",
    "views/studio/words/layerSettings.ts",
    "views/studio/words/shieldPolicy.ts",
    "views/studio/words/vocabulary.ts",
)


@pytest.mark.parametrize("case", cases(), ids=lambda case: case["name"])
def test_an_agents_policy_is_said_as_the_studio_says_it(case: Dict[str, Any]) -> None:
    assert view_of(case) == case["view"]


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for one in value.values():
            yield from _strings(one)
    elif isinstance(value, (tuple, list)):
        for one in value:
            yield from _strings(one)


def _words_of_the_page() -> List[str]:
    """The sentences `/policy` shares with the page, a name in one left out."""
    shared = [
        *_strings(policy_model.GROUP_WORDS),
        *_strings(policy_model.BEHAVIOUR_SAYS),
        *_strings(policy_model.BEHAVIOUR_MEANS),
        *_strings(policy_model.ACTION_WORDS),
        *_strings(policy_model.LIMIT_WORDS),
        *_strings(policy_model.WHERE_WORDS),
        *_strings(policy_model.CREDENTIALS_WORDS),
        *_strings(policy_model.STATE_WORDS),
        *(one for says, why, _ in policy_model.ALWAYS_WITH_YOU for one in (says, why)),
        *_strings(policy_view.DECISION_WORDS),
        policy_model.DOES_TITLE,
        policy_model.PERMISSIONS_TITLE,
        policy_model.PERMISSIONS_ASKS,
        policy_model.LEVELS_TITLE,
        policy_model.LEVELS_ASKS,
        policy_model.RULES_TITLE,
        policy_model.RULES_ASKS,
        policy_model.TIGHTENS,
        policy_model.NO_RULE,
        policy_model.BY_DEFAULT,
        policy_model.ALWAYS_TITLE,
        policy_model.ALWAYS_INTRO,
        policy_model.MARKED,
        policy_model.HIDDEN_SAYS,
        policy_model.HIDDEN_TOO,
        policy_model.NOTHING_YET,
        policy_model.NOTHING_HERE,
        policy_model.USES_DESTROYING,
        policy_model.ASKS_DESTROYING,
        policy_model.IN_TIME,
        *_strings(policy_model.CAP_WORDS),
        *_strings(policy_model.ALSO_IN_RULES),
        *_strings(policy_model.ALSO_IN_SHIELD),
        policy_model.STRICTEST,
        policy_model.WAITING_TITLE,
        policy_model.WAITING_WHERE,
        policy_model.waiting_words(0),
        policy_model.NO_CHANGES,
        policy_model.PREVIEW_SPACES,
        policy_model.PREVIEW_NO_SPACE,
        policy_changes.SAVED,
        policy_changes.CONFLICT,
        policy_changes.NEVER_LOOSENED,
        policy_changes.TOOLS_EMPTY.rstrip("."),
    ]
    with_a_name = [
        policy_model.NO_POLICY.split(". ")[0],
        policy_model.KEPT_OWN,
        policy_view.read_only_says("{name}"),
        policy_view.updater_says("{name}"),
    ]
    return [
        *shared,
        *(
            piece
            for one in with_a_name
            for piece in one.split("{name}")
            if piece.strip()
        ),
    ]


@pytest.mark.skipif(
    not (STUDIO / WORDS[0]).exists(), reason="The Studio is not checked out beside."
)
def test_the_words_are_those_of_the_page() -> None:
    written = " ".join((STUDIO / path).read_text() for path in WORDS)
    # A string cut over two lines is one sentence.
    written = re.sub(r"['`\"]\s*\+\s*['`\"]", "", written)
    written = re.sub(r"\s+", " ", written.replace("\\'", "'"))
    missing = [one for one in _words_of_the_page() if one not in written]
    assert missing == []
