"""On-demand check of the installed version against the latest public Release.

Nothing in the app calls GitHub on its own. Diagnóstico asks only when the
user presses "Buscar actualizaciones". Release builds compare ``vX.Y.Z``;
``dev`` and ``dev-<sha>`` still fetch the latest Release and show it, without
comparing. The app never downloads or runs an installer, and never shows
release notes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from http import HTTPStatus

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .app_version import (
    installed_version,
    is_development_version,
    release_parts,
)

_log = logging.getLogger(__name__)

# Public releases of this repository. No token: the endpoint is public.
GITHUB_REPOSITORY = "FacundoTripelhorn/facturadorE"
RELEASES_LATEST_URL = (
    f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
)
RELEASE_URL_PREFIX = f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/"

# One attempt. httpx does not retry; the caller must not loop.
CHECK_TIMEOUT_SECONDS = 5.0
# A Release payload larger than this is not a version check we can show.
RESPONSE_MAX_BYTES = 1_000_000

_ACCEPT = "Accept"
_USER_AGENT_HEADER = "User-Agent"
_API_VERSION_HEADER = "X-GitHub-Api-Version"
_ACCEPT_GITHUB = "application/vnd.github+json"
_USER_AGENT = "facturador"
_API_VERSION = "2022-11-28"
_RATE_LIMIT_REMAINING = "x-ratelimit-remaining"
_RATE_LIMIT_EXHAUSTED = "0"
# Substring of GitHub's rate-limit error message.
_RATE_LIMIT_TEXT = "rate limit"
_DATE_DISPLAY = "%d/%m/%Y"


class UpdateStatus(StrEnum):
    """What Diagnóstico shows after the user asks."""

    DEVELOPMENT = "development"
    UP_TO_DATE = "up_to_date"
    UPDATE_AVAILABLE = "update_available"
    OFFLINE = "offline"
    RATE_LIMITED = "rate_limited"
    UNEXPECTED = "unexpected"
    NOT_COMPARABLE = "not_comparable"


class _GithubRelease(BaseModel):
    """The fields of ``releases/latest`` this check reads. Anything else
    is ignored; a missing or mistyped field is an unexpected response."""

    model_config = ConfigDict(extra="ignore")

    tag_name: str = Field(min_length=1, max_length=64)
    html_url: str = Field(min_length=1, max_length=300)
    published_at: datetime


@dataclass(frozen=True)
class PublishedRelease:
    tag: str
    published_on: str
    url: str


@dataclass(frozen=True)
class UpdateResult:
    status: UpdateStatus
    installed: str
    published: PublishedRelease | None = None


def github_client() -> httpx.Client:
    """One-shot client: 5 s timeout, no redirects, no retries."""
    return httpx.Client(
        timeout=CHECK_TIMEOUT_SECONDS,
        follow_redirects=False,
        headers={
            _ACCEPT: _ACCEPT_GITHUB,
            _USER_AGENT_HEADER: _USER_AGENT,
            _API_VERSION_HEADER: _API_VERSION,
        },
    )


def check_update(*, http: httpx.Client | None = None) -> UpdateResult:
    """Fetch the latest Release and, for a ``vX.Y.Z`` install, compare.

    Development builds still query GitHub so Diagnóstico can show the
    published version. When ``http`` is omitted, this opens and closes
    :func:`github_client`. Any failure becomes a status the page can
    render; it does not propagate.
    """
    installed = installed_version()
    if http is not None:
        return _query_release(installed, http)
    try:
        with github_client() as client:
            return _query_release(installed, client)
    except Exception:
        # The page stays up: a bug in the client still renders as an error.
        _log.exception("published-version check failed")
        return UpdateResult(UpdateStatus.UNEXPECTED, installed)


def _query_release(installed: str, http: httpx.Client) -> UpdateResult:
    try:
        response = http.get(RELEASES_LATEST_URL)
    except httpx.TransportError as exc:
        _log.warning("published-version check offline (%s)", type(exc).__name__)
        return UpdateResult(UpdateStatus.OFFLINE, installed)
    if _is_rate_limited(response):
        _log.warning("published-version check hit the GitHub rate limit")
        return UpdateResult(UpdateStatus.RATE_LIMITED, installed)
    published = _read_release(response)
    if published is None:
        return UpdateResult(UpdateStatus.UNEXPECTED, installed)
    return UpdateResult(_status_for(installed, published.tag), installed, published)


def _status_for(installed: str, published_tag: str) -> UpdateStatus:
    if is_development_version(installed):
        return UpdateStatus.DEVELOPMENT
    installed_parts = release_parts(installed)
    published_parts = release_parts(published_tag)
    if installed_parts is None or published_parts is None:
        return UpdateStatus.NOT_COMPARABLE
    if published_parts > installed_parts:
        return UpdateStatus.UPDATE_AVAILABLE
    return UpdateStatus.UP_TO_DATE


def _is_rate_limited(response: httpx.Response) -> bool:
    code = response.status_code
    if code == HTTPStatus.TOO_MANY_REQUESTS:
        return True
    if code != HTTPStatus.FORBIDDEN:
        return False
    if response.headers.get(_RATE_LIMIT_REMAINING) == _RATE_LIMIT_EXHAUSTED:
        return True
    return _RATE_LIMIT_TEXT in _message(response).lower()


def _message(response: httpx.Response) -> str:
    if len(response.content) > RESPONSE_MAX_BYTES:
        return ""
    try:
        data = response.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    message = data.get("message")
    if isinstance(message, str):
        return message
    return ""


def _read_release(response: httpx.Response) -> PublishedRelease | None:
    payload = _json_object(response)
    if payload is None:
        return None
    try:
        raw = _GithubRelease.model_validate(payload)
    except ValidationError:
        _log.warning("published-version check: unexpected release fields")
        return None
    if release_parts(raw.tag_name) is None:
        _log.warning("published-version check: tag is not vX.Y.Z")
        return None
    url = f"{RELEASE_URL_PREFIX}{raw.tag_name}"
    if raw.html_url != url:
        _log.warning("published-version check: release URL was not the tag page")
        return None
    return PublishedRelease(
        tag=raw.tag_name,
        published_on=raw.published_at.date().strftime(_DATE_DISPLAY),
        url=url,
    )


def _json_object(response: httpx.Response) -> dict[str, object] | None:
    if response.status_code != HTTPStatus.OK:
        _log.warning("published-version check: HTTP %s", response.status_code)
        return None
    if len(response.content) > RESPONSE_MAX_BYTES:
        _log.warning("published-version check: response is too large")
        return None
    try:
        data = response.json()
    except ValueError:
        _log.warning("published-version check: invalid JSON")
        return None
    if not isinstance(data, dict):
        _log.warning("published-version check: JSON is not an object")
        return None
    parsed: dict[str, object] = {}
    for key, value in data.items():
        if not isinstance(key, str):
            _log.warning("published-version check: JSON key is not a string")
            return None
        parsed[key] = value
    return parsed
