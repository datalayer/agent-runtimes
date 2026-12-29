# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""What every command of `agent benchmarks` shares.

The group itself, the client it asks, the options each command takes the
same way (`--api-key`, `--billing-entity-uid`, `--json`), and the one place
an HTTP failure becomes a line: ``403: <what the service said>`` and exit 1,
never a traceback.
"""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Callable, Optional

import requests
import typer
from reactor.cli import AlphabeticalGroup
from rich.console import Console

if TYPE_CHECKING:
    # For the annotations only: Typer drives its own copy of Click from 0.29.
    import click

from agent_runtimes.evals.remote.evals import make_client as _remote_client
from agent_runtimes.evals.remote.evaluators import UnexecutableEvaluatorError

console = Console()
errors = Console(stderr=True)

#: The headings `agent benchmarks --help` groups its commands under, by job.
SUITES = "Suites"
RUN = "Run"
COMPARE = "Compare"
PUBLISH = "Publish"
EVALS = "Evals"
LIVE = "Live"
PANELS = (SUITES, RUN, COMPARE, PUBLISH, EVALS, LIVE)

#: What core's `_fetch` raises for an HTTP failure.
_FAILED = re.compile(
    r"^Failed to request the URL \S+ \(status=(\d+)(?:, body=(.*))?\)$", re.S
)


def _said(status: int, body: str) -> str:
    """What the service said, on one line."""
    text = (body or "").strip()
    try:
        decoded = json.loads(text) if text else None
    except ValueError:
        decoded = None
    if isinstance(decoded, dict) and "detail" in decoded:
        detail = decoded["detail"]
        if isinstance(detail, str):
            text = detail
        elif isinstance(detail, dict):
            # A refusal with its reasons: `{"message": ..., "problems": [...]}`.
            problems = [
                f"{item.get('code')}: {item.get('detail') or item.get('message')}"
                if isinstance(item, dict)
                else str(item)
                for item in detail.get("problems") or []
            ]
            text = " ".join(
                part
                for part in (str(detail.get("message") or ""), "; ".join(problems))
                if part
            )
        elif isinstance(detail, list):
            # FastAPI's validation errors.
            text = "; ".join(
                f"{'.'.join(str(part) for part in item.get('loc') or [])}: {item.get('msg')}"
                if isinstance(item, dict)
                else str(item)
                for item in detail
            )
    text = " ".join(text.split())
    if not text:
        try:
            text = HTTPStatus(status).phrase
        except ValueError:
            text = "the service refused"
    return text[:400]


def http_failure_line(error: BaseException) -> Optional[str]:
    """``<status>: <what the service said>`` for an HTTP failure; None otherwise.

    Parameters
    ----------
    error : BaseException
        What a command raised.

    Returns
    -------
    str or None
        The line to print, or None when the error is not an HTTP failure.
    """
    if isinstance(error, requests.HTTPError):
        if error.response is None:
            return None
        return f"{error.response.status_code}: {_said(error.response.status_code, error.response.text)}"
    if isinstance(error, RuntimeError):
        found = _FAILED.match(str(error))
        if found is None:
            return None
        status = int(found.group(1))
        return f"{status}: {_said(status, found.group(2) or '')}"
    return None


class BenchmarksGroup(AlphabeticalGroup):
    """The group: its commands listed by job, and an HTTP failure of any of them one line, exit 1.

    An `AlphabeticalGroup`, so the reactor keeps this class as it is: the
    headings in `PANELS` order, each listed alphabetically.
    """

    def list_commands(self, ctx: click.Context) -> list[str]:
        """The commands by job, the headings in `PANELS` order, then alphabetically.

        Parameters
        ----------
        ctx : click.Context
            The context of the invocation.

        Returns
        -------
        list[str]
            The command names.
        """

        def place(name: str) -> tuple[int, str]:
            panel = getattr(self.commands[name], "rich_help_panel", None)
            return (PANELS.index(panel) if panel in PANELS else len(PANELS), name)

        return sorted(super().list_commands(ctx), key=place)

    def invoke(self, ctx: click.Context) -> Any:
        """Run the command, turning an HTTP failure into its line.

        Parameters
        ----------
        ctx : click.Context
            The context of the invocation.

        Returns
        -------
        Any
            What the command returned.
        """
        try:
            return super().invoke(ctx)
        except UnexecutableEvaluatorError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(1) from None
        except (RuntimeError, requests.HTTPError) as error:
            line = http_failure_line(error)
            if line is None:
                raise
            typer.echo(line, err=True)
            raise typer.Exit(1) from None


app = typer.Typer(
    name="benchmarks",
    cls=BenchmarksGroup,
    help=(
        "Run, compare and publish benchmarks, and grade with the eval catalogue.\n\n"
        "A benchmark is a suite of tasks on Datalayer, each graded by evals. "
        "An eval is one comparison of the catalogue (contains, equals, llm-judge...): "
        "`agent benchmarks evals ls` lists them."
    ),
    invoke_without_command=True,
    pretty_exceptions_show_locals=False,
)


@app.callback()
def benchmarks_callback(ctx: typer.Context) -> None:
    """Show the benchmarks help when no command is given."""
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


def sub_app(name: str, help: str) -> typer.Typer:
    """A command group under `agent benchmarks`.

    Parameters
    ----------
    name : str
        The group's name.
    help : str
        Its one-line description.

    Returns
    -------
    typer.Typer
        The group, showing its help when no command is given.
    """
    return typer.Typer(
        name=name,
        help=help,
        no_args_is_help=True,
        pretty_exceptions_show_locals=False,
    )


def make_client(token: Optional[str] = None) -> Any:
    """The client every command asks: the one place tests replace.

    Parameters
    ----------
    token : str, optional
        The API key; the environment's when absent.

    Returns
    -------
    Any
        An `AgentClient`.
    """
    return _remote_client(token=token)


def api_key_option() -> Any:
    """The `--api-key` option."""
    return typer.Option(None, "--api-key", help="API key.")


def billing_option() -> Any:
    """The `--billing-entity-uid` option."""
    return typer.Option(
        None,
        "--billing-entity-uid",
        help="Billing Entity UID context (organization/team/user).",
    )


def json_option(what: str = "the answer") -> Any:
    """The `--json` option.

    Parameters
    ----------
    what : str
        What is printed as JSON.

    Returns
    -------
    Any
        The option.
    """
    return typer.Option(False, "--json", help=f"Print {what} as JSON.")


def print_json(payload: Any) -> None:
    """Print a payload as JSON on standard output.

    Parameters
    ----------
    payload : Any
        What to print.
    """
    typer.echo(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def narrator(as_json: bool) -> Callable[..., None]:
    """Where progress is said: standard error when the answer is JSON.

    Parameters
    ----------
    as_json : bool
        Whether the answer is printed as JSON.

    Returns
    -------
    Callable
        A `print` of a rich console.
    """
    return errors.print if as_json else console.print


def confirm(question: str, yes: bool) -> None:
    """Ask before something is removed, unless `--yes`.

    Parameters
    ----------
    question : str
        What is asked.
    yes : bool
        Whether `--yes` was given.
    """
    if not yes:
        typer.confirm(question, abort=True)


def parse_json(value: Optional[str], option: str) -> Any:
    """A JSON value given on the command line.

    Parameters
    ----------
    value : str, optional
        The text given.
    option : str
        The option it was given to, named in the refusal.

    Returns
    -------
    Any
        The decoded value, None when nothing was given.
    """
    if value is None:
        return None
    try:
        return json.loads(value)
    except ValueError as error:
        raise typer.BadParameter(f"{option} is not JSON: {error}") from None


def percent(value: Any) -> str:
    """A rate as a percentage, `n/a` when there is none.

    Parameters
    ----------
    value : Any
        A rate between 0 and 1.

    Returns
    -------
    str
        The percentage.
    """
    return f"{float(value) * 100:.1f}%" if isinstance(value, (int, float)) else "n/a"
