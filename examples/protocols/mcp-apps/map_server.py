# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# Modelled on the `map-server` example of MCP Apps
# (https://github.com/modelcontextprotocol/ext-apps, Apache-2.0 / MIT): the
# two tools, their parameters and the geocoding through Nominatim are
# upstream's; the server is written anew in Python and its page draws a flat
# map with Leaflet, loaded as a module, where upstream bundles a globe.

"""An MCP server whose tool shows a place on a map: an app whose page loads a
library and map tiles from origins it declares, and searches through its server.

Run over stdio, as an agent's runtime starts it::

    python examples/protocols/mcp-apps/map_server.py
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import httpx
from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

#: The page of the app, by its address.
PAGE = "ui://map/app.html"

#: Where the page loads the MCP Apps SDK and Leaflet from.
LIBRARY_ORIGIN = "https://unpkg.com"

#: Where the page loads its map tiles from, as images.
TILES_ORIGIN = "https://tile.openstreetmap.org"

#: OpenStreetMap's search, asked by the server: the page itself connects nowhere.
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

#: Nominatim's usage policy: one request a second at most, and who asks.
NOMINATIM_INTERVAL = 1.1
USER_AGENT = "agent-runtimes-mcp-apps-example/1.0 (https://datalayer.ai)"

_asked = {"at": 0.0}
_one_at_a_time = asyncio.Lock()


async def search_places(query: str) -> list[dict[str, Any]]:
    """
    The places OpenStreetMap finds for a name or an address.

    Parameters
    ----------
    query : str
        A place's name or an address.

    Returns
    -------
    list[dict[str, Any]]
        At most five places, each with its ``displayName``, ``lat``, ``lon``
        and ``boundingBox`` (``west``, ``south``, ``east``, ``north``).
    """
    async with _one_at_a_time:
        wait = NOMINATIM_INTERVAL - (time.monotonic() - _asked["at"])
        if wait > 0:
            await asyncio.sleep(wait)
        _asked["at"] = time.monotonic()
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(
                NOMINATIM_URL,
                params={"q": query, "format": "json", "limit": "5"},
                headers={"User-Agent": USER_AGENT},
            )
    response.raise_for_status()
    places = []
    for found in response.json():
        south, north, west, east = (float(value) for value in found["boundingbox"])
        places.append(
            {
                "displayName": found["display_name"],
                "lat": float(found["lat"]),
                "lon": float(found["lon"]),
                "boundingBox": {
                    "west": west,
                    "south": south,
                    "east": east,
                    "north": north,
                },
            }
        )
    return places


def box_text(box: dict[str, float]) -> str:
    """
    A bounding box in words.

    Parameters
    ----------
    box : dict[str, float]
        ``west``, ``south``, ``east`` and ``north``, in degrees.

    Returns
    -------
    str
        The four sides, to four decimals.
    """
    return (
        f"W:{box['west']:.4f}, S:{box['south']:.4f}, "
        f"E:{box['east']:.4f}, N:{box['north']:.4f}"
    )


def create_server() -> MCPServer:
    """
    The server: a map for a bounding box, and the search that finds one.

    Returns
    -------
    MCPServer
        A server with ``show_map``, ``geocode`` and the map's page.
    """
    apps = Apps()

    @apps.tool(
        resource_uri=PAGE,
        title="Show Map",
        description=(
            "Display an interactive map zoomed to a bounding box. Use the "
            "geocode tool first to find the bounding box of a place."
        ),
    )
    def show_map(
        west: float = -0.5,
        south: float = 51.3,
        east: float = 0.3,
        north: float = 51.7,
        label: str = "",
    ) -> CallToolResult:
        """
        A map of a bounding box.

        Parameters
        ----------
        west : float
            Western longitude (-180 to 180).
        south : float
            Southern latitude (-90 to 90).
        east : float
            Eastern longitude (-180 to 180).
        north : float
            Northern latitude (-90 to 90).
        label : str
            What the place is called, shown on the map.

        Returns
        -------
        CallToolResult
            The box in words, and as fields for the page.
        """
        box = {
            "west": max(-180.0, min(west, 180.0)),
            "south": max(-90.0, min(south, 90.0)),
            "east": max(-180.0, min(east, 180.0)),
            "north": max(-90.0, min(north, 90.0)),
        }
        named = f" ({label})" if label else ""
        return CallToolResult(
            content=[TextContent(type="text", text=f"Map of {box_text(box)}{named}.")],
            structured_content={**box, "label": label},
        )

    apps.add_html_resource(
        PAGE,
        Path(__file__).with_name("map_app.html").read_text(encoding="utf-8"),
        title="Map",
        description="A place on a map of OpenStreetMap.",
        # The library and the tiles are scripts, styles and images: nothing
        # is fetched, so no `connect_domains`.
        csp=ResourceCsp(resource_domains=[LIBRARY_ORIGIN, TILES_ORIGIN]),
        prefers_border=True,
    )
    server = MCPServer("Map", extensions=[apps])

    # A tool with no page of its own: the model calls it before `show_map`,
    # and the map's page calls it for its search box, through the host.
    @server.tool(
        title="Geocode",
        description=(
            "Search for places with OpenStreetMap. Returns the coordinates and "
            "the bounding box of up to 5 matches."
        ),
    )
    async def geocode(query: str) -> CallToolResult:
        """
        The places a name or an address may be.

        Parameters
        ----------
        query : str
            A place's name or an address, such as ``Brussels`` or
            ``Golden Gate Bridge``.

        Returns
        -------
        CallToolResult
            The matches, numbered, with their coordinates and bounding boxes.
        """
        try:
            places = await search_places(query)
        except (httpx.HTTPError, KeyError, ValueError) as failed:
            return CallToolResult(
                content=[TextContent(type="text", text=f"The search failed: {failed}")],
                is_error=True,
            )
        if not places:
            return CallToolResult(
                content=[
                    TextContent(type="text", text=f"No place found for {query!r}.")
                ],
                structured_content={"places": []},
            )
        lines = [
            f"{number}. {place['displayName']}\n"
            f"   Coordinates: {place['lat']:.6f}, {place['lon']:.6f}\n"
            f"   Bounding box: {box_text(place['boundingBox'])}"
            for number, place in enumerate(places, start=1)
        ]
        return CallToolResult(
            content=[TextContent(type="text", text="\n\n".join(lines))],
            structured_content={"places": places},
        )

    return server


if __name__ == "__main__":
    create_server().run(transport="stdio")
