# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""``agent conformance``: your agents against a standard, from a terminal.

One group per standard of the catalogue (``agentspecs/standards``), named by
its id — ``agent conformance aarm``, ``agent conformance aiuc-1``,
``agent conformance iso-42001`` — each with the same two commands:

- ``controls`` lists the standard's controls, as the catalogue carries them;
- ``report`` answers every control: of a deployment
  (``--deployment <uid>``) or of an organization (``--organization <uid>``)
  on Datalayer, read with your credentials, or — with neither — of this
  machine, from what the Shield kept here.

``agent conformance standards`` lists the standards. A standard with
commands of its own has them in its group: AARM's receipts, their
verification, its deferrals, its seven components and its conformance tests
(:mod:`agent_runtimes.commands.aarm`).

A report evidences; it never certifies. The sentence that says so is on
every report.
"""

from __future__ import annotations

import json
from typing import Any

import typer

from agent_runtimes.commands import aarm as aarm_commands

app = typer.Typer(
    name="conformance",
    help="Your agents against a standard: AARM, AIUC-1, ISO/IEC 42001.",
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)

#: The groups a standard brings beside ``controls`` and ``report``, by its id.
OWN_COMMANDS: dict[str, typer.Typer] = {"aarm": aarm_commands.app}

_MARK = {
    "met": "✓",
    "partly": "~",
    "organizations": "○",
    "third_party": "○",
    "not_applicable": "-",
}


def _catalogue() -> list[Any]:
    from agentspecs.standards import STANDARD_CATALOGUE

    return list(STANDARD_CATALOGUE.values())


def _standard(standard_id: str) -> Any:
    from agentspecs.standards import get_standard

    found = get_standard(standard_id)
    if found is None:
        typer.echo(f"The catalogue installed has no standard {standard_id}.", err=True)
        raise typer.Exit(2)
    return found


def _titled(standard: Any) -> str:
    """A standard's name with its version, said once (``AARM 1.0``, ``AIUC-1 2026.4``)."""
    name, version = str(standard.name), str(standard.version)
    return name if version in name else f"{name} {version}"


def _local_inputs(standard_id: str) -> Any:
    """What this machine's Shield can show: its receipts verified and, for AARM, its tests."""
    from agent_shield.aarm import (
        LocalSigner,
        ReceiptLog,
        default_key_path,
        public_keys,
        selftest,
        verify,
    )
    from agent_shield.conformance import Inputs

    rows = ReceiptLog().rows()
    keys = public_keys()
    key_path = default_key_path()
    if key_path.is_file():
        signer = LocalSigner()
        keys[signer.key_id] = signer.public_key()
    return Inputs(
        aarm=selftest.run() if standard_id == "aarm" else None,
        receipts=verify(rows, keys).to_json() if rows else None,
    )


def _read(path: str, standard_id: str, output: str) -> Any:
    """A report of Datalayer's, read with the person's credentials."""
    import httpx

    from agent_runtimes.agent.launch import NotSignedIn, make_client

    try:
        client, token = make_client()
    except NotSignedIn as error:
        typer.echo(f"{error} Sign in to read a report on Datalayer.", err=True)
        raise typer.Exit(2) from None
    base = str(client.urls.ai_agents_url).rstrip("/")
    try:
        answer = httpx.get(
            f"{base}/api/ai-agents/v1/conformance{path}",
            params={"standard": standard_id, "format": output},
            headers={"Authorization": f"Bearer {token}"},
            timeout=120,
        )
    except httpx.HTTPError as error:
        typer.echo(f"Datalayer could not be reached: {error}", err=True)
        raise typer.Exit(1) from None
    if answer.status_code != 200:
        json_answer = "json" in answer.headers.get("content-type", "")
        detail = answer.json().get("detail") if json_answer else answer.text
        typer.echo(f"The report was refused ({answer.status_code}): {detail}", err=True)
        raise typer.Exit(1)
    return answer.text if output == "markdown" else answer.json()["report"]


def _say(assessment: dict[str, Any], of: str) -> None:
    """An assessment in lines: each control, its status, what is missing."""
    name, version = assessment["standard_name"], str(assessment["version"])
    titled = name if version in name else f"{name} {version}"
    typer.echo(f"{titled}, {of}, assessed {assessment['assessed_at']}")
    if assessment.get("version_notice"):
        typer.echo(assessment["version_notice"])
    typer.echo("")
    for control in assessment["controls"]:
        mark = _MARK.get(control["status"], "?")
        typer.echo(
            f"{mark} {control['control']} {control['title']}: {control['status_words']}"
        )
        for missing in control.get("missing") or []:
            typer.echo(f"    missing: {missing}")
    counts = ", ".join(
        f"{count} {status.replace('_', ' ')}"
        for status, count in assessment["by_status"].items()
        if count
    )
    typer.echo("")
    typer.echo(counts)
    typer.echo("")
    typer.echo(assessment["disclaimer"])


def _group(standard_id: str, standard: Any) -> typer.Typer:  # noqa: C901
    """A standard's group: ``controls`` and ``report``, beside its own commands.

    ``standard`` is None for a standard that has commands of its own and is
    not in the catalogue installed: its commands stay, and ``controls`` and
    ``report`` say what is missing.
    """
    group = OWN_COMMANDS.get(standard_id) or typer.Typer(
        no_args_is_help=True, pretty_exceptions_show_locals=False
    )
    group.info.name = standard_id
    titled = _titled(standard) if standard is not None else standard_id.upper()
    group.info.help = f"{titled}: its controls and your report."

    @group.command("controls")
    def controls(
        as_json: bool = typer.Option(False, "--json", help="The controls as JSON."),
    ) -> None:
        """List the standard's controls."""
        found = _standard(standard_id)
        live = [control for control in found.controls if not control.retired]
        if as_json:
            typer.echo(
                json.dumps(
                    [
                        {
                            "id": control.id,
                            "title": control.title,
                            "domain": control.domain,
                            "application": control.application,
                        }
                        for control in live
                    ],
                    indent=2,
                )
            )
            return
        names = {domain.id: domain.name for domain in found.domains}
        domain = None
        for control in live:
            if control.domain != domain:
                domain = control.domain
                typer.echo(f"{domain} {names.get(domain, '')}".rstrip())
            typer.echo(f"  {control.id}  {control.title} ({control.application})")
        typer.echo("")
        typer.echo(f"{len(live)} controls of {_titled(found)}.")

    @group.command("report")
    def report(
        deployment: str = typer.Option(
            "", "--deployment", help="A deployment's uid: its report on Datalayer."
        ),
        organization: str = typer.Option(
            "", "--organization", help="An organization's uid: its report on Datalayer."
        ),
        as_json: bool = typer.Option(False, "--json", help="The report as JSON."),
        markdown: bool = typer.Option(
            False, "--markdown", help="The report as Markdown (Datalayer's reports)."
        ),
    ) -> None:
        """Answer every control: of a deployment, an organization, or this machine."""
        if deployment and organization:
            typer.echo("Name a deployment or an organization, not both.", err=True)
            raise typer.Exit(2)
        if deployment or organization:
            path = (
                f"/deployments/{deployment}"
                if deployment
                else f"/organizations/{organization}"
            )
            if markdown:
                typer.echo(_read(path, standard_id, "markdown"))
                return
            found = _read(path, standard_id, "json")
            if as_json:
                typer.echo(json.dumps(found, indent=2))
                return
            _say(found["assessment"], f"{found['scope']} {found['name']}")
            return
        if markdown:
            typer.echo(
                "--markdown is for a deployment's or an organization's report.",
                err=True,
            )
            raise typer.Exit(2)
        from agent_shield.conformance import assess

        assessment = assess(
            _standard(standard_id), _local_inputs(standard_id)
        ).to_json()
        if as_json:
            typer.echo(json.dumps(assessment, indent=2))
            return
        _say(assessment, "this machine")
        typer.echo("")
        typer.echo(
            "Read from this machine's Shield alone. A deployment's report has its "
            "policies, its record and its organization's documents: --deployment <uid>."
        )

    return group


@app.command("standards")
def standards(
    as_json: bool = typer.Option(False, "--json", help="The standards as JSON."),
) -> None:
    """List the standards of the catalogue."""
    found = _catalogue()
    if as_json:
        typer.echo(
            json.dumps(
                [
                    {
                        "id": standard.id,
                        "name": standard.name,
                        "version": standard.version,
                        "controls": len(standard.controls),
                    }
                    for standard in found
                ],
                indent=2,
            )
        )
        return
    for standard in found:
        typer.echo(
            f"{standard.id}  {_titled(standard)}, "
            f"{len(standard.controls)} controls: agent conformance {standard.id} report"
        )


_by_id = {str(standard.id): standard for standard in _catalogue()}
for _standard_id in [*_by_id, *(name for name in OWN_COMMANDS if name not in _by_id)]:
    app.add_typer(_group(_standard_id, _by_id.get(_standard_id)))
