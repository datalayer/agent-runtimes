# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Additions of the Personal Agent Protocol's unpublished draft 1.1, each off until a host turns it on.

A runtime speaks the Personal Agent Protocol 1.0 as published, and announces nothing else.
Upstream's draft 1.1 adds to it, and says of itself that it can change until it is published.
Two of its additions concern a personal agent's sign-in, are standard OAuth and Web Bot Auth,
and a 1.0 company accepts or ignores them. A host may turn each on:

``AGENT_RUNTIMES_PAP_OFFLINE_ACCESS``
    A sign-in names the ``offline_access`` scope when the company's issuer lists it in its
    ``scopes_supported``. Some issuers give a refresh token only to a sign-in that asked for
    it. It is never one of the scopes granted.

``AGENT_RUNTIMES_PAP_OPERATOR_SIGNS_OAUTH``
    The operator signature a host contributes (``pap.operatorSigner``) also signs the agent's
    requests to a company's pushed authorization request, token, device authorization and
    revocation endpoints, over their content digest (:func:`operator_signer`).

``AGENT_RUNTIMES_PAP_COMPANY_TERMS``
    An HTTPS URL of the terms of service for talking with a company served at an agent's
    address and calling its APIs: linked as ``tos_uri`` on each entry of its ``poppy.json``
    (§3.1). It informs a person, and is never their acceptance. A 1.0 personal agent
    ignores the field.

``AGENT_RUNTIMES_PAP_COMPANY_IMPLEMENTATION_FEEDBACK``
    A company served at an agent's address also serves draft 1.1, beside the version it
    publishes: ``poppy.json`` stays that version's document and links the 1.1 one, which
    lists ``organization.implementation_feedback_uri``, and the company takes implementation
    reports there, outside any Session (§3.5): each is verified before it is attributed,
    kept as data, and answered 202. Draft 1.1 defines this and 1.0 does not, so it is the one
    addition that puts 1.1 on the wire.

Each is off by default, and each needs a Personal Agent Protocol SDK that has it: the SDK's
pre-release ``personal-agent-protocol==1.1.0a2`` (``1.1.0a6`` for implementation feedback),
which an installation names itself, since ``pip`` never takes a pre-release otherwise. The
stable SDK (1.0.x) has none: a setting turned on there is refused, saying which SDK it
needs, instead of being silently off.

As a personal agent, a runtime sends no implementation report: nothing here builds or signs
one.
"""

from __future__ import annotations

import inspect
import os
from typing import Any

#: A sign-in asks for ``offline_access`` when the issuer lists it.
OFFLINE_ACCESS_ENV = "AGENT_RUNTIMES_PAP_OFFLINE_ACCESS"
#: The operator signature also signs the requests to the OAuth endpoints.
OPERATOR_SIGNS_OAUTH_ENV = "AGENT_RUNTIMES_PAP_OPERATOR_SIGNS_OAUTH"
#: The terms of service a company served at an agent's address links on each entry.
COMPANY_TERMS_ENV = "AGENT_RUNTIMES_PAP_COMPANY_TERMS"
#: A company served at an agent's address also serves draft 1.1 and takes implementation reports.
COMPANY_IMPLEMENTATION_FEEDBACK_ENV = (
    "AGENT_RUNTIMES_PAP_COMPANY_IMPLEMENTATION_FEEDBACK"
)
#: The scope that asks an issuer for a refresh token (OpenID Connect Core 11).
OFFLINE_ACCESS_SCOPE = "offline_access"
#: The SDK release that first has the draft's additions.
DRAFT_SDK = "1.1.0a2"
#: The SDK release that first has implementation feedback (upstream's draft through 1dccb1c).
IMPLEMENTATION_FEEDBACK_SDK = "1.1.0a6"
#: The protocol version that defines implementation feedback.
DRAFT_PROTOCOL_VERSION = "1.1"

_ON = frozenset({"1", "true", "yes", "on"})
_OFF = frozenset({"", "0", "false", "no", "off"})


class PoppyDraftUnavailable(RuntimeError):
    """A draft 1.1 addition is turned on and the installed SDK does not have it."""


def _sdk_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("personal-agent-protocol")
    except PackageNotFoundError:
        import personal_agent_protocol

        return str(getattr(personal_agent_protocol, "__version__", "unknown"))


def sdk_has_offline_access() -> bool:
    """Whether the installed SDK's Device Sign-In reads the issuer's ``scopes_supported``."""
    from personal_agent_protocol import DeviceSignInClient

    return "scopes_supported" in inspect.signature(DeviceSignInClient.begin).parameters


def sdk_has_oauth_signatures() -> bool:
    """Whether the installed SDK's operator signer can sign the OAuth endpoints' requests."""
    from personal_agent_protocol.operator_signatures import WebBotAuthSigner

    return "oauth_endpoints" in inspect.signature(WebBotAuthSigner.__init__).parameters


def sdk_has_terms() -> bool:
    """Whether the installed SDK's company links terms of service (``CompanyConfig.tos_uris``)."""
    import dataclasses

    from personal_agent_protocol.company import CompanyConfig

    return any(field.name == "tos_uris" for field in dataclasses.fields(CompanyConfig))


def sdk_has_implementation_feedback() -> bool:
    """Whether the installed SDK's company takes implementation reports
    (``CompanyConfig.implementation_feedback``).
    """
    import dataclasses

    from personal_agent_protocol.company import CompanyConfig

    return any(
        field.name == "implementation_feedback"
        for field in dataclasses.fields(CompanyConfig)
    )


_SDK_HAS = {
    OFFLINE_ACCESS_ENV: sdk_has_offline_access,
    OPERATOR_SIGNS_OAUTH_ENV: sdk_has_oauth_signatures,
    COMPANY_TERMS_ENV: sdk_has_terms,
    COMPANY_IMPLEMENTATION_FEEDBACK_ENV: sdk_has_implementation_feedback,
}
#: The SDK release a setting needs, when it is not the first with the draft's additions.
_SDK_SINCE = {COMPANY_IMPLEMENTATION_FEEDBACK_ENV: IMPLEMENTATION_FEEDBACK_SDK}


def _unavailable(setting: str) -> PoppyDraftUnavailable:
    return PoppyDraftUnavailable(
        f"{setting} is on, and the installed personal-agent-protocol ({_sdk_version()}) does "
        f"not have what it turns on: install "
        f"personal-agent-protocol=={_SDK_SINCE.get(setting, DRAFT_SDK)}, or leave "
        f"{setting} off"
    )


def enabled(setting: str, chosen: bool | None = None) -> bool:
    """Whether an addition is on: ``chosen`` when the host said, else its environment variable.

    Off by default. A value that is neither on nor off is refused, and so is an addition
    turned on with an SDK that does not have it (:class:`PoppyDraftUnavailable`).
    """
    if chosen is None:
        said = os.environ.get(setting, "").strip().lower()
        if said in _OFF:
            return False
        if said not in _ON:
            raise ValueError(f"{setting} is true or false")
    elif not chosen:
        return False
    if not _SDK_HAS[setting]():
        raise _unavailable(setting)
    return True


def offline_access(chosen: bool | None = None) -> bool:
    """Whether a sign-in asks for ``offline_access`` when the issuer lists it."""
    return enabled(OFFLINE_ACCESS_ENV, chosen)


def operator_signs_oauth(chosen: bool | None = None) -> bool:
    """Whether the operator signature also signs the requests to the OAuth endpoints."""
    return enabled(OPERATOR_SIGNS_OAUTH_ENV, chosen)


def company_terms(chosen: str | None = None) -> str | None:
    """The terms of service a company served at an agent's address links on each entry of its
    ``poppy.json`` (§3.1): ``chosen`` when the host said, else ``AGENT_RUNTIMES_PAP_COMPANY_TERMS``;
    None, the default, for none. An HTTPS URL, with an SDK that links it, or refused.
    """
    said = (os.environ.get(COMPANY_TERMS_ENV, "") if chosen is None else chosen).strip()
    if not said:
        return None
    if not said.startswith("https://") or any(char.isspace() for char in said):
        raise ValueError(f"{COMPANY_TERMS_ENV} is an HTTPS URL")
    if not sdk_has_terms():
        raise _unavailable(COMPANY_TERMS_ENV)
    return said


def company_terms_config(terms: str | None) -> dict[str, Any]:
    """What ``terms`` adds to a company's ``CompanyConfig``: ``tos_uris`` on its agent, its
    OpenAPI API and its MCP server; nothing without terms, the stable SDK's configuration.
    """
    if terms is None:
        return {}
    return {"tos_uris": {"agent": terms, "openapi": terms, "mcp": terms}}


def company_implementation_feedback(chosen: bool | None = None) -> bool:
    """Whether a company served at an agent's address takes implementation reports (§3.5)."""
    return enabled(COMPANY_IMPLEMENTATION_FEEDBACK_ENV, chosen)


def company_protocol_versions(
    published: str, implementation_feedback: bool | None = None
) -> tuple[str, ...]:
    """The versions a company served at an agent's address serves: ``published`` alone, or
    draft 1.1 beside it when it takes implementation reports, which 1.0 does not define.
    ``poppy.json`` stays the document of ``published`` and links the 1.1 one.
    """
    if (
        not company_implementation_feedback(implementation_feedback)
        or published == DRAFT_PROTOCOL_VERSION
    ):
        return (published,)
    return (published, DRAFT_PROTOCOL_VERSION)


def sign_in_scopes(metadata: Any, on: bool) -> dict[str, Any]:
    """What a sign-in is given so that it names ``offline_access`` when the issuer lists it.

    The issuer's ``scopes_supported``, for the SDK to read, when the addition is on; nothing
    otherwise, and the request then names the account scopes alone, as the stable SDK does.
    """
    if not on:
        return {}
    return {"scopes_supported": getattr(metadata, "scopes_supported", None)}


def operator_signer(
    key: Any,
    *,
    signature_agent: str,
    oauth_endpoints: bool | None = None,
    **options: Any,
) -> Any:
    """The SDK's ``WebBotAuthSigner`` for a host's ``pap.operatorSigner``.

    With the addition on (``oauth_endpoints``, else ``AGENT_RUNTIMES_PAP_OPERATOR_SIGNS_OAUTH``)
    it also signs the requests to the OAuth endpoints; off, it is the signer the stable SDK
    makes, which signs the requests that carry the Session header.
    """
    from personal_agent_protocol.operator_signatures import WebBotAuthSigner

    if operator_signs_oauth(oauth_endpoints):
        return WebBotAuthSigner(
            key, signature_agent=signature_agent, oauth_endpoints=True, **options
        )
    return WebBotAuthSigner(key, signature_agent=signature_agent, **options)


__all__ = [
    "COMPANY_IMPLEMENTATION_FEEDBACK_ENV",
    "COMPANY_TERMS_ENV",
    "DRAFT_PROTOCOL_VERSION",
    "DRAFT_SDK",
    "IMPLEMENTATION_FEEDBACK_SDK",
    "OFFLINE_ACCESS_ENV",
    "OFFLINE_ACCESS_SCOPE",
    "OPERATOR_SIGNS_OAUTH_ENV",
    "PoppyDraftUnavailable",
    "company_implementation_feedback",
    "company_protocol_versions",
    "company_terms",
    "company_terms_config",
    "enabled",
    "offline_access",
    "operator_signer",
    "operator_signs_oauth",
    "sdk_has_implementation_feedback",
    "sdk_has_oauth_signatures",
    "sdk_has_offline_access",
    "sdk_has_terms",
    "sign_in_scopes",
]
