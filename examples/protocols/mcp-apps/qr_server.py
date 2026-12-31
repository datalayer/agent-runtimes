# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# Adapted from the `qr-server` example of MCP Apps
# (https://github.com/modelcontextprotocol/ext-apps, Apache-2.0 / MIT): the
# tool's parameters and the image it returns are upstream's; the server is
# rewritten on the `mcp` SDK's Apps extension, says the code in words too, and
# its page draws the code itself where the `qrcode` package is not installed.

"""An MCP server whose tool turns a text into a QR code, drawn in an app.

Run over stdio, as an agent's runtime starts it::

    python examples/protocols/mcp-apps/qr_server.py
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent

#: The page of the app, by its address.
PAGE = "ui://qr/app.html"

#: Where the page loads the MCP Apps SDK from, and the library it draws a
#: code with when the server sent no image: declared, else its frame blocks it.
SDK_ORIGIN = "https://unpkg.com"

#: The error correction levels, by their letter, with what each recovers.
ERROR_CORRECTION = {"L": "7%", "M": "15%", "Q": "25%", "H": "30%"}


def qr_png(
    text: str,
    box_size: int,
    border: int,
    error_correction: str,
    fill_color: str,
    back_color: str,
) -> str | None:
    """
    The QR code of a text as a PNG, when the ``qrcode`` package is installed.

    Parameters
    ----------
    text : str
        What the code says.
    box_size : int
        The side of one module, in pixels.
    border : int
        The quiet zone around the code, in modules.
    error_correction : str
        ``L``, ``M``, ``Q`` or ``H``.
    fill_color : str
        The colour of the modules: a name or ``#rrggbb``.
    back_color : str
        The colour behind them.

    Returns
    -------
    str or None
        The image in base64, or ``None`` without the package: the page then
        draws the code itself.
    """
    try:
        import qrcode
        from qrcode import constants
    except ImportError:
        return None
    levels = {
        "L": constants.ERROR_CORRECT_L,
        "M": constants.ERROR_CORRECT_M,
        "Q": constants.ERROR_CORRECT_Q,
        "H": constants.ERROR_CORRECT_H,
    }
    code = qrcode.QRCode(
        error_correction=levels[error_correction], box_size=box_size, border=border
    )
    code.add_data(text)
    code.make(fit=True)
    image = code.make_image(fill_color=fill_color, back_color=back_color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def create_server() -> MCPServer:
    """
    The server: one tool with a page.

    Returns
    -------
    MCPServer
        A server with ``generate_qr`` and the page it is drawn in.
    """
    apps = Apps()

    @apps.tool(
        resource_uri=PAGE,
        title="Generate QR Code",
        description="Generate a QR code from a text or a URL.",
    )
    def generate_qr(
        text: str = "https://modelcontextprotocol.io",
        box_size: int = 10,
        border: int = 4,
        error_correction: str = "M",
        fill_color: str = "black",
        back_color: str = "white",
    ) -> CallToolResult:
        """
        The QR code of a text.

        Parameters
        ----------
        text : str
            The text or URL to encode.
        box_size : int
            The side of one module, in pixels (1 to 40).
        border : int
            The quiet zone around the code, in modules (0 to 16).
        error_correction : str
            How much of the code may be lost: L (7%), M (15%), Q (25%), H (30%).
        fill_color : str
            The colour of the modules: a name such as ``red`` or ``#rrggbb``.
        back_color : str
            The colour behind them.

        Returns
        -------
        CallToolResult
            What the code says in words, its settings for the page, and the
            image when the server can draw it.
        """
        level = error_correction.upper()
        if level not in ERROR_CORRECTION:
            level = "M"
        settings: dict[str, Any] = {
            "text": text,
            "boxSize": max(1, min(box_size, 40)),
            "border": max(0, min(border, 16)),
            "errorCorrection": level,
            "fillColor": fill_color,
            "backColor": back_color,
        }
        said = TextContent(
            type="text",
            text=(
                f"QR code of {text!r} (error correction {level}: "
                f"{ERROR_CORRECTION[level]} of the code may be lost)."
            ),
        )
        try:
            png = qr_png(
                text,
                settings["boxSize"],
                settings["border"],
                level,
                fill_color,
                back_color,
            )
        except ValueError as refused:
            # A colour the imaging library does not know, or a text too long.
            return CallToolResult(
                content=[
                    TextContent(type="text", text=f"No QR code was made: {refused}")
                ],
                is_error=True,
            )
        if png is None:
            return CallToolResult(content=[said], structured_content=settings)
        return CallToolResult(
            content=[said, ImageContent(type="image", data=png, mime_type="image/png")],
            structured_content=settings,
        )

    apps.add_html_resource(
        PAGE,
        Path(__file__).with_name("qr_app.html").read_text(encoding="utf-8"),
        title="QR code",
        description="A QR code, drawn.",
        csp=ResourceCsp(resource_domains=[SDK_ORIGIN]),
    )
    return MCPServer("QR Code", extensions=[apps])


if __name__ == "__main__":
    create_server().run(transport="stdio")
