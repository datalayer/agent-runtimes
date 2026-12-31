# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# The sandbox server of the reference host of MCP Apps
# (https://github.com/modelcontextprotocol/ext-apps, Apache-2.0 / MIT):
# `examples/basic-host/serve.ts`, its sandbox half, ported to Python. The
# content security policy is built as upstream builds it.

"""The sandbox proxy of the MCP Apps examples, served from an origin of its own.

A host draws an app in two frames: its sandbox proxy, from another origin than
the host's page, and inside it the app's page. This serves the proxy page
(``sandbox.html``) with the content security policy the app's page declared,
which the host sends in the ``csp`` query parameter: a header, which the page
cannot change. The examples' page runs on ``localhost``; this listens on
``127.0.0.1``, another origin::

    python examples/protocols/mcp-apps/sandbox_server.py --port 8770
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, Response
from starlette.routing import Route

#: Where the proxy listens unless told otherwise.
HOST = "127.0.0.1"
PORT = 8770

SANDBOX_PAGE = Path(__file__).with_name("sandbox.html")

# What a domain may not contain: `;` and newlines would open another
# directive, quotes would inject a keyword such as 'unsafe-eval', a space
# would inject a second source.
_UNSAFE_IN_A_DOMAIN = re.compile(r"[;\r\n'\" ]")


def sanitize_csp_domains(domains: Any) -> list[str]:
    """
    The entries of a list of domains that are safe in a policy.

    Parameters
    ----------
    domains : Any
        What a page declared for one kind of domain: a list of strings, when
        it is well formed.

    Returns
    -------
    list[str]
        The strings among them without a character that could break out of
        the directive; nothing for what is no list.
    """
    if not isinstance(domains, list):
        return []
    return [
        domain
        for domain in domains
        if isinstance(domain, str) and not _UNSAFE_IN_A_DOMAIN.search(domain)
    ]


def build_csp_header(csp: Any = None) -> str:
    """
    The ``Content-Security-Policy`` of the proxy, and so of the app's page.

    Parameters
    ----------
    csp : Any
        The ``_meta.ui.csp`` of the app's page (``resourceDomains``,
        ``connectDomains``, ``frameDomains``, ``baseUriDomains``), or nothing.

    Returns
    -------
    str
        The policy: the page's own origin and inline code, the domains it
        declared for what it loads and connects to, no frame, no plugin and
        no base address unless declared.
    """
    declared = csp if isinstance(csp, dict) else {}
    resource = " ".join(sanitize_csp_domains(declared.get("resourceDomains")))
    connect = " ".join(sanitize_csp_domains(declared.get("connectDomains")))
    frame = " ".join(sanitize_csp_domains(declared.get("frameDomains")))
    base_uri = " ".join(sanitize_csp_domains(declared.get("baseUriDomains")))
    directives = [
        # Default: same origin and inline styles and scripts (bundled apps).
        "default-src 'self' 'unsafe-inline'",
        # Scripts: same origin, inline, eval (some libraries), blob (workers).
        f"script-src 'self' 'unsafe-inline' 'unsafe-eval' blob: data: {resource}",
        f"style-src 'self' 'unsafe-inline' blob: data: {resource}",
        f"img-src 'self' data: blob: {resource}",
        f"font-src 'self' data: blob: {resource}",
        f"media-src 'self' data: blob: {resource}",
        # Network requests: same origin and the declared API or tile domains.
        f"connect-src 'self' {connect}",
        f"worker-src 'self' blob: {resource}",
        # Nested frames, plugins and the base address: blocked unless declared.
        f"frame-src {frame}" if frame else "frame-src 'none'",
        "object-src 'none'",
        f"base-uri {base_uri}" if base_uri else "base-uri 'none'",
    ]
    return "; ".join(directive.strip() for directive in directives)


def csp_of_query(value: str | None) -> Any:
    """
    The policy domains in a ``csp`` query parameter.

    Parameters
    ----------
    value : str | None
        The parameter: the page's ``_meta.ui.csp`` as JSON, or nothing.

    Returns
    -------
    Any
        What it parses to, ``None`` when it is absent or no JSON: the proxy
        is then served with the policy that declares no domain.
    """
    if not value:
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


async def sandbox(request: Request) -> Response:
    """
    Serve the proxy page under the policy its address asks for.

    Parameters
    ----------
    request : Request
        A request for ``/`` or ``/sandbox.html``, with ``csp`` or without.

    Returns
    -------
    Response
        The page, never cached: each load takes the policy of its own address.
    """
    return HTMLResponse(
        SANDBOX_PAGE.read_text(encoding="utf-8"),
        headers={
            "Content-Security-Policy": build_csp_header(
                csp_of_query(request.query_params.get("csp"))
            ),
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
            "Access-Control-Allow-Origin": "*",
        },
    )


async def nothing_else(request: Request) -> Response:
    """
    Refuse every other address.

    Parameters
    ----------
    request : Request
        A request for anything but the proxy page.

    Returns
    -------
    Response
        A 404 that says what is served here.
    """
    return PlainTextResponse("Only sandbox.html is served on this port", 404)


def create_app() -> Starlette:
    """
    The application that serves the proxy.

    Returns
    -------
    Starlette
        ``/`` and ``/sandbox.html`` answer the page; the rest, 404.
    """
    return Starlette(
        routes=[
            Route("/", sandbox),
            Route("/sandbox.html", sandbox),
            Route("/{path:path}", nothing_else),
        ]
    )


def main() -> None:
    """Serve the proxy until stopped."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    print(f"MCP Apps sandbox proxy: http://{args.host}:{args.port}/sandbox.html")
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
