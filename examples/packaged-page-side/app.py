# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""An agent whose page side is a file of its folder.

Its dial is ``components/dial.js``, beside this file. ``agent agentspecs package
app.py`` puts it in the agent's wheel; installed beside the server that
runs the agent, the page draws the dial from that server::

    agent agentspecs package app.py
    pip install dist/agent_app_dial_desk-0.0.1-py3-none-any.whl
    agent agentspecs run app.py --web
"""

from agent_runtimes.agents import Agent

app = Agent(
    id="dial-desk",
    name="Dial desk",
    description="A desk with a dial of its own, drawn from its package.",
    kind="widget",
    extends="conversationalist",
    # Its interface (R8): the conversation, its page laid out with
    # the Canvas's blocks, and the components it packages.
    ui=[
        {"plugin": "chat"},
        {"plugin": "page-layout"},
        {"plugin": "app-page"},
        {"plugin": "canvas-blocks"},
        {"plugin": "app-components"},
    ],
)

app.custom_component(
    "Dial",
    description="A dial, from nothing to its most.",
    source="components/dial.js",
    props={
        "type": "object",
        "properties": {
            "label": {"type": "string"},
            "most": {"type": "number", "default": 100},
        },
        "required": ["label"],
    },
    shows=["value"],
    height=120,
)

# A page of its own: a widget's page whose output the Dial draws.
app.output("load", "Dial", title="Load", label="Load", most=100)


@app.page
def load(seats: int = 42) -> int:
    """How loaded the desk is: its seats taken."""
    return seats
