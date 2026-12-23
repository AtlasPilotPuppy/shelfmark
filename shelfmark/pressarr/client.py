"""Small client for the Pressarr REST API.

Pressarr does the searching and downloading; Shelfmark only lists, asks and fetches files.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

import requests

from shelfmark.core.config import config
from shelfmark.core.utils import normalize_http_url
from shelfmark.download.network import get_session

_CONNECT_TIMEOUT = 5
_READ_TIMEOUT = 30
# A wanted search asks every indexer and may run an AI ranking pass.
_SEARCH_TIMEOUT = 180


class PressarrError(Exception):
    """Pressarr could not be reached or refused the request."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def configured_url(value: object = None) -> str:
    """The Pressarr base URL, or ``""`` when the integration is off."""
    raw = str(value if value is not None else config.get("PRESSARR_URL", "") or "").strip()
    return normalize_http_url(raw) if raw else ""


class PressarrClient:
    """Calls to one Pressarr instance. Ids are integers, so no caller text reaches a path."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def _request(
        self,
        method: str,
        path: str,
        *,
        read_timeout: int = _READ_TIMEOUT,
        stream: bool = False,
        expected: int = HTTPStatus.OK,
        **kwargs: Any,
    ) -> requests.Response:
        try:
            response = get_session().request(
                method,
                f"{self.base_url}/api/v1/{path}",
                timeout=(_CONNECT_TIMEOUT, read_timeout),
                allow_redirects=False,
                stream=stream,
                **kwargs,
            )
        except requests.exceptions.RequestException as exc:
            msg = f"Pressarr request failed: {type(exc).__name__}"
            raise PressarrError(msg) from exc
        if response.status_code != expected:
            response.close()
            msg = f"Pressarr answered {response.status_code} to {method} {path}"
            raise PressarrError(msg, response.status_code)
        return response

    def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._request(method, path, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            msg = f"Pressarr sent no JSON for {path}"
            raise PressarrError(msg) from exc

    def status(self) -> Any:
        return self._json("GET", "system/status")

    def magazines(self) -> Any:
        return self._json("GET", "magazine", params={"sortKey": "title", "sortDir": "asc"})

    def issues(self, magazine_id: int) -> Any:
        return self._json("GET", "issue", params={"magazineId": magazine_id})

    def lookup(self, query: str) -> Any:
        """Magazine titles known to the metadata providers, tracked or not."""
        return self._json("GET", "magazine/lookup", params={"query": query})

    def search_releases(self, query: str) -> Any:
        """Every indexer's results for free text. Nothing is grabbed."""
        return self._json("GET", "search", params={"query": query}, read_timeout=_SEARCH_TIMEOUT)

    def root_folders(self) -> Any:
        return self._json("GET", "rootfolder")

    def quality_profiles(self) -> Any:
        return self._json("GET", "qualityprofile")

    def add_magazine(self, payload: dict[str, Any]) -> Any:
        return self._json("POST", "magazine", json=payload, expected=HTTPStatus.CREATED)

    def magazine_cover(self, magazine_id: int) -> requests.Response:
        return self._request("GET", f"magazine/{magazine_id}/cover", stream=True)

    def issue_cover(self, issue_id: int) -> requests.Response:
        return self._request("GET", f"issue/{issue_id}/cover", stream=True)

    def issue_file(self, issue_id: int) -> requests.Response:
        return self._request("GET", f"issue/{issue_id}/file", stream=True)

    def search_issue(self, issue_id: int) -> Any:
        """Pressarr's "search now". It auto-grabs only if enabled in Pressarr's settings."""
        return self._json("POST", f"search/wanted/{issue_id}", read_timeout=_SEARCH_TIMEOUT)

    def grab(self, payload: dict[str, Any]) -> Any:
        return self._json("POST", "search/grab", json=payload, read_timeout=60)
