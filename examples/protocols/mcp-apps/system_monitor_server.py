# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# Modelled on the `system-monitor-server` example of MCP Apps
# (https://github.com/modelcontextprotocol/ext-apps, Apache-2.0 / MIT): the
# two tools and the shape of what they return are upstream's; the readings
# (psutil, else /proc) and the page are written anew in Python, without a build.

"""An MCP server with a tool for the model (the machine it runs on) and a tool
for its app alone, which the app polls to draw the processors and the memory.

Run over stdio, as an agent's runtime starts it::

    python examples/protocols/mcp-apps/system_monitor_server.py
"""

from __future__ import annotations

import os
import platform
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

try:
    import psutil
except ImportError:  # The readings are then /proc's, on Linux.
    psutil = None

#: The page of the app, by its address.
PAGE = "ui://system-monitor/app.html"

#: Where the page loads the MCP Apps SDK from: declared, else its frame blocks it.
SDK_ORIGIN = "https://unpkg.com"

_PROC = Path("/proc")


def _proc_lines(name: str) -> list[str]:
    """The lines of a file of /proc, none where there is no such file."""
    try:
        return (_PROC / name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _meminfo() -> dict[str, int]:
    """/proc/meminfo, in bytes by field."""
    fields: dict[str, int] = {}
    for line in _proc_lines("meminfo"):
        name, _, rest = line.partition(":")
        value = rest.split()
        if value and value[0].isdigit():
            fields[name] = int(value[0]) * 1024
    return fields


def cpu_model() -> str:
    """
    The processor's name.

    Returns
    -------
    str
        Its model as the machine says it, ``"Unknown"`` when it does not.
    """
    for line in _proc_lines("cpuinfo"):
        if line.lower().startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.processor() or "Unknown"


def cpu_cores() -> list[dict[str, float]]:
    """
    Each core's idle and total time since the machine started.

    Returns
    -------
    list[dict[str, float]]
        ``idle`` and ``total`` seconds of each core: the page draws the use
        between two readings. Empty where the machine tells neither psutil
        nor /proc.
    """
    if psutil is not None:
        # Linux counts a guest's time in `user` too: left out of the total.
        return [
            {
                "idle": times.idle,
                "total": float(sum(times))
                - getattr(times, "guest", 0.0)
                - getattr(times, "guest_nice", 0.0),
            }
            for times in psutil.cpu_times(percpu=True)
        ]
    cores: list[dict[str, float]] = []
    ticks = float(os.sysconf("SC_CLK_TCK")) if hasattr(os, "sysconf") else 100.0
    for line in _proc_lines("stat"):
        name, *values = line.split()
        if name.startswith("cpu") and name != "cpu" and len(values) >= 4:
            # user nice system idle iowait irq softirq steal: guests are in user.
            times = [float(value) / ticks for value in values[:8]]
            cores.append({"idle": times[3], "total": sum(times)})
    return cores


def memory() -> dict[str, int]:
    """
    The memory of the machine.

    Returns
    -------
    dict[str, int]
        ``totalBytes``, ``usedBytes``, ``freeBytes`` (what a program can
        still take) and ``usedPercent``; zeros where the machine tells
        neither psutil nor /proc.
    """
    if psutil is not None:
        read = psutil.virtual_memory()
        total, available = int(read.total), int(read.available)
    else:
        fields = _meminfo()
        total = fields.get("MemTotal", 0)
        available = fields.get("MemAvailable", fields.get("MemFree", 0))
    used = max(total - available, 0)
    return {
        "totalBytes": total,
        "usedBytes": used,
        "freeBytes": available,
        "usedPercent": round(100 * used / total) if total else 0,
    }


def uptime_seconds() -> float:
    """
    How long the machine has been up.

    Returns
    -------
    float
        Seconds since it started, ``0.0`` when it does not tell.
    """
    if psutil is not None:
        return max(time.time() - psutil.boot_time(), 0.0)
    for line in _proc_lines("uptime"):
        return float(line.split()[0])
    return 0.0


def system_info() -> dict[str, Any]:
    """
    What does not change while the machine runs.

    Returns
    -------
    dict[str, Any]
        ``hostname``, ``platform``, ``arch``, ``cpu`` (``model``, ``count``)
        and ``memory`` (``totalBytes``).
    """
    return {
        "hostname": socket.gethostname(),
        "platform": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "cpu": {"model": cpu_model(), "count": os.cpu_count() or 0},
        "memory": {"totalBytes": memory()["totalBytes"]},
    }


def system_stats() -> dict[str, Any]:
    """
    What changes: one reading for the app's poll.

    Returns
    -------
    dict[str, Any]
        ``cpu.cores``, ``memory``, ``uptime.seconds`` and the ``timestamp``
        of the reading.
    """
    read = memory()
    return {
        "cpu": {"cores": cpu_cores()},
        "memory": {
            "usedBytes": read["usedBytes"],
            "usedPercent": read["usedPercent"],
            "freeBytes": read["freeBytes"],
        },
        "uptime": {"seconds": round(uptime_seconds())},
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _gigabytes(size: int) -> str:
    return f"{size / 1024**3:.1f} GB"


def create_server() -> MCPServer:
    """
    The server: a tool the model calls, a tool the app polls, one page.

    Returns
    -------
    MCPServer
        A server with ``get_system_info``, ``poll_system_stats`` and the page.
    """
    apps = Apps()

    @apps.tool(
        resource_uri=PAGE,
        title="Get System Info",
        description=(
            "Returns the machine's hostname, platform, processor and memory, "
            "with a live monitor of its processors and memory."
        ),
    )
    def get_system_info() -> CallToolResult:
        """
        The machine the server runs on.

        Returns
        -------
        CallToolResult
            The machine in a sentence, and as fields for the page.
        """
        info = system_info()
        return CallToolResult(
            content=[
                TextContent(
                    type="text",
                    text=(
                        f"{info['hostname']} runs {info['platform']} "
                        f"({info['arch']}) on {info['cpu']['count']} cores "
                        f"({info['cpu']['model']}) with "
                        f"{_gigabytes(info['memory']['totalBytes'])} of memory."
                    ),
                )
            ],
            structured_content=info,
        )

    # For the app alone: the model is not offered a tool it would call in a loop.
    @apps.tool(
        resource_uri=PAGE,
        visibility=["app"],
        title="Poll System Stats",
        description=(
            "Returns one reading of the processors' times, the memory in use "
            "and the uptime. For the monitor's page."
        ),
    )
    def poll_system_stats() -> CallToolResult:
        """
        One reading of what changes.

        Returns
        -------
        CallToolResult
            The reading in a sentence, and as fields for the page.
        """
        stats = system_stats()
        return CallToolResult(
            content=[
                TextContent(
                    type="text",
                    text=(
                        f"Memory in use: {stats['memory']['usedPercent']}% "
                        f"({_gigabytes(stats['memory']['usedBytes'])}); up for "
                        f"{stats['uptime']['seconds']} seconds; "
                        f"{len(stats['cpu']['cores'])} cores read."
                    ),
                )
            ],
            structured_content=stats,
        )

    apps.add_html_resource(
        PAGE,
        Path(__file__).with_name("system_monitor_app.html").read_text(encoding="utf-8"),
        title="System monitor",
        description="The processors and the memory of the machine, live.",
        csp=ResourceCsp(resource_domains=[SDK_ORIGIN]),
        prefers_border=True,
    )
    return MCPServer("System Monitor", extensions=[apps])


if __name__ == "__main__":
    create_server().run(transport="stdio")
