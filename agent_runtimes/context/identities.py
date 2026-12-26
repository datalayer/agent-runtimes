# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""
Request-scoped identity context for passing OAuth tokens to skill execution.

This module provides a context variable to store OAuth identities during request
processing, allowing skill executors to access tokens without threading them
through all the pydantic-ai layers.

Usage:
    ```python
    # In the transport layer (vercel_ai.py):
    from agent_runtimes.context.identities import set_request_identities, clear_request_identities

    async def handle_vercel_request(self, request: Request):
        identities = body.get("identities")
        set_request_identities(identities)
        try:
            # Process request...
        finally:
            clear_request_identities()

    # In skill executor or toolset:
    from agent_runtimes.context.identities import get_identity_env

    env = get_identity_env()  # Returns {"GITHUB_TOKEN": "...", ...}
    ```
"""

from __future__ import annotations

import contextvars
import logging
from typing import Any

logger = logging.getLogger(__name__)

# Context variable to store the user JWT for the current request.
# This is used by OTEL hooks to resolve ``datalayer.user_uid``.
_request_user_jwt: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_user_jwt",
    default=None,
)

# Context variable to store identities for the current request
_request_identities: contextvars.ContextVar[list[dict[str, Any]] | None] = (
    contextvars.ContextVar(
        "request_identities",
        default=None,
    )
)


def set_request_user_jwt(token: str | None) -> None:
    """Set the authenticated user JWT for the current request context."""
    _request_user_jwt.set(token)


def get_request_user_jwt() -> str | None:
    """Get the authenticated user JWT for the current request context."""
    return _request_user_jwt.get()


def clear_request_user_jwt() -> None:
    """Clear the user JWT for the current request context."""
    _request_user_jwt.set(None)


def set_request_identities(identities: list[dict[str, Any]] | None) -> None:
    """
    Set the identities for the current request context.

    Args:
        identities: List of identity objects with provider and accessToken.
    """
    _request_identities.set(identities)
    if identities:
        providers = [i.get("provider") for i in identities]
        logger.debug(f"Set request identities for providers: {providers}")


def get_request_identities() -> list[dict[str, Any]] | None:
    """
    Get the identities for the current request context.

    Returns:
        List of identity objects, or None if not set.
    """
    return _request_identities.get()


def clear_request_identities() -> None:
    """
    Clear the identities for the current request context.
    """
    _request_identities.set(None)


def get_identity_env() -> dict[str, str]:
    """
    Get environment variables for identities in the current request context.

    Maps OAuth identities of the providers in `IDENTITY_ENV` to their
    environment variable names (github -> GITHUB_TOKEN, ...); an identity of
    any other provider is not mapped at all.

    While the turn runs code, the handle of its code run too
    (``AGENT_RUNTIMES_CODE_RUN``): what a skill's script sends back to the
    runtime so that its call is taken for this run's and no other's.

    Returns:
        Dictionary of environment variable names to token values.
    """
    env: dict[str, str] = {}
    # Lazily: the enforcement imports half the runtime, this module nothing.
    from agent_runtimes.agents.enforcement import CODE_RUN_ENV, code_run_handle

    handle = code_run_handle()
    if handle:
        env[CODE_RUN_ENV] = handle
    identities = get_request_identities()
    if not identities:
        return env

    # The identities come from the request's body: whoever calls names the
    # provider. Only the providers listed here reach the code's environment,
    # under the one variable each is listed with: a provider named otherwise
    # never picks a variable of its own (`DATALAYER_USER_TOKEN`,
    # `JUPYTER_TOKEN`, ...) in the sandbox the code runs in.
    for identity in identities:
        if not isinstance(identity, dict):
            continue
        provider = str(identity.get("provider") or "").lower()
        access_token = identity.get("accessToken")
        if not provider or not isinstance(access_token, str) or not access_token:
            continue
        env_var = IDENTITY_ENV.get(provider)
        if env_var is None:
            logger.warning(
                "An identity of an unknown provider is not put in the code's environment."
            )
            continue
        env[env_var] = access_token
        logger.debug("Mapped identity %s -> %s", provider, env_var)

    return env


#: The providers whose identity reaches the code a turn runs, and the one
#: variable each is put in: no other provider, and no other variable.
IDENTITY_ENV: dict[str, str] = {
    "github": "GITHUB_TOKEN",
    "gitlab": "GITLAB_TOKEN",
    "google": "GOOGLE_ACCESS_TOKEN",
    "microsoft": "AZURE_ACCESS_TOKEN",
    "bitbucket": "BITBUCKET_TOKEN",
    "linkedin": "LINKEDIN_ACCESS_TOKEN",
    "kaggle": "KAGGLE_API_TOKEN",
    "huggingface": "HUGGINGFACE_TOKEN",
    "slack": "SLACK_TOKEN",
    "notion": "NOTION_TOKEN",
}


class IdentityContextManager:
    """
    Context manager for setting identities during request processing.

    Usage:
        async with IdentityContextManager(identities):
            # Process request...
    """

    def __init__(self, identities: list[dict[str, Any]] | None):
        self.identities = identities
        self._token: contextvars.Token[list[dict[str, Any]] | None] | None = None

    def __enter__(self) -> "IdentityContextManager":
        self._token = _request_identities.set(self.identities)
        if self.identities:
            providers = [i.get("provider") for i in self.identities]
            logger.debug(f"Entering identity context for providers: {providers}")
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        if self._token is not None:
            _request_identities.reset(self._token)
            logger.debug("Exited identity context")

    async def __aenter__(self) -> "IdentityContextManager":
        return self.__enter__()

    async def __aexit__(
        self, exc_type: object, exc_val: object, exc_tb: object
    ) -> None:
        self.__exit__(exc_type, exc_val, exc_tb)
