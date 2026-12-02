# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""The ``agent-protocols`` Reactor Extension: the protocol plugins, delivered together.

An Extension in Reactor's sense only groups plugins as a unit of delivery:
it has no lifecycle, contributes nothing and cannot be enabled. Advertised
under ``datalayer.reactor.extensions``, so a Reactor host that discovers
extensions gets every protocol plugin; :func:`build_protocols_reactor`
registers it directly.

Every protocol of the agentspecs catalogue is a plugin here, its manifest
filled from its spec (:mod:`.manifest`); A2UI, AG-UI and TAP, implemented
outside a protocol plugin, are listed by plugins that contribute nothing
(:mod:`.listed`).
"""

from __future__ import annotations

from reactor import ExtensionManifest, ReactorExtension

EXTENSION = "agent-protocols"


def extension() -> ReactorExtension:
    """The entry point (``datalayer.reactor.extensions``)."""
    from . import core_plugin
    from .a2a.plugin import plugin as a2a
    from .agentic_commerce.plugin import plugin as agentic_commerce
    from .listed import listed_plugins
    from .mcp import plugin as mcp
    from .pact.plugin import plugin as pact
    from .poppy import plugin as poppy
    from .ucp.plugin import plugin as ucp
    from .web_bot_auth.plugin import plugin as web_bot_auth

    return ReactorExtension(
        manifest=ExtensionManifest(
            name=EXTENSION,
            version="1.0.0",
            display_name="Agent protocols",
            description="MCP, A2A, Web Bot Auth, UCP, the Agentic Commerce Protocol, PACT and PAP, each a plugin; their extensions its contribution points. A2UI, AG-UI and TAP, implemented elsewhere, listed by a plugin of their own.",
            octicon="plug",
            emoji="🔌",
        ),
        plugins=[
            core_plugin(),
            mcp(),
            a2a(),
            web_bot_auth(),
            ucp(),
            agentic_commerce(),
            pact(),
            poppy(),
            *listed_plugins(),
        ],
    )


__all__ = ["EXTENSION", "extension"]
