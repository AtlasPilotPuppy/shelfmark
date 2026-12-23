"""Routes for the Magazines page: a login-gated proxy in front of Pressarr.

Release download links can carry an indexer API key, so they stay on the server: a search
hands the browser an opaque token per result and a grab names the token.
"""

from __future__ import annotations

import re
import secrets
import time
from collections import OrderedDict
from functools import wraps
from typing import TYPE_CHECKING, Any, ParamSpec

from flask import Response, jsonify, request, session
from werkzeug.http import parse_options_header

from shelfmark.core.auth_modes import load_active_auth_mode
from shelfmark.core.logger import setup_logger
from shelfmark.pressarr import search
from shelfmark.pressarr.client import PressarrClient, PressarrError, configured_url

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    import requests
    from flask import Flask
    from flask.typing import ResponseReturnValue

logger = setup_logger(__name__)

P = ParamSpec("P")

_NOT_CONFIGURED = "Magazines are not configured: set the Pressarr URL in the settings"
_UNAVAILABLE = "Pressarr could not be reached; see the log."
_NOT_FOUND = "Pressarr has nothing there"
_EXPIRED = "That search result has expired; search again"
_GRAB_FAILED = "Pressarr did not start the download; see its activity page."

_GRABBABLE_PROTOCOLS = {"torrent", "usenet"}
_COVER_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_MAX_RESULTS = 200
_MAX_TOKENS = 4000
_TOKEN_TTL_SECONDS = 3600
_MAX_QUERY = 200
_CHUNK = 64 * 1024

# token -> (expiry, grab payload). The app runs one gevent worker, so process memory is shared.
_releases: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()


def _remember(payload: dict[str, Any]) -> str:
    token = secrets.token_urlsafe(16)
    _releases[token] = (time.monotonic() + _TOKEN_TTL_SECONDS, payload)
    while len(_releases) > _MAX_TOKENS:
        _releases.popitem(last=False)
    return token


def _recall(token: str) -> dict[str, Any] | None:
    entry = _releases.get(token)
    if entry is None or entry[0] < time.monotonic():
        return None
    return entry[1]


def _magazine_view(item: dict[str, Any]) -> dict[str, Any]:
    stats = item.get("statistics") or {}
    return {
        "id": item.get("id"),
        "title": item.get("title") or "",
        "publisher": item.get("publisher"),
        "frequency": item.get("frequency"),
        "monitored": bool(item.get("monitored")),
        "has_cover": bool(item.get("coverPath")),
        "issue_count": stats.get("issueCount", 0),
        "available_count": stats.get("availableCount", 0),
    }


def _issue_view(item: dict[str, Any]) -> dict[str, Any]:
    file = item.get("file") or {}
    return {
        "id": item.get("id"),
        "number": item.get("number"),
        "title": item.get("title"),
        "year": item.get("year"),
        "month": item.get("month"),
        "day": item.get("day"),
        "publication_date": item.get("publicationDate"),
        "status": item.get("status"),
        "has_cover": bool(item.get("coverPath")),
        "file": {"format": file.get("format"), "size": file.get("size")} if file else None,
    }


def _issue_order(issue: dict[str, Any]) -> list[int]:
    return [issue.get(key) or 0 for key in ("year", "month", "day", "id")]


def _grab_token(
    target: dict[str, Any], *, title: str, download_url: str, guid: str, protocol: str
) -> str | None:
    """A token for grabbing this release, or None if Pressarr could not fetch it."""
    if protocol not in _GRABBABLE_PROTOCOLS or not (download_url or guid.startswith("magnet:")):
        return None
    return _remember(
        target | {"title": title, "downloadUrl": download_url, "guid": guid, "protocol": protocol}
    )


def _search_views(
    magazine: dict[str, Any], releases: list[dict[str, Any]], *, admin: bool
) -> list[dict[str, Any]]:
    """Views of a free search's releases. Only an admin gets tokens to grab them."""
    target = {"magazineId": magazine.get("magazine_id"), "magazine": search.add_fields(magazine)}
    ordered = sorted(releases, key=lambda r: bool(r.get("isBlocklisted")))
    views = []
    for r in ordered[:_MAX_RESULTS]:
        title, protocol = r.get("title") or "", r.get("protocol") or ""
        token = None
        if admin:
            token = _grab_token(
                target,
                title=title,
                download_url=r.get("downloadUrl") or "",
                guid=r.get("guid") or "",
                protocol=protocol,
            )
        views.append(
            {
                "token": token,
                "title": title,
                "indexer": r.get("source") or r.get("indexer") or "",
                "protocol": protocol,
                "size": r.get("size") or 0,
                "age": r.get("age"),
                "seeders": r.get("seeders"),
                "language": r.get("language"),
                "score": round(r.get("score") or 0, 1),
                "ai_verdict": None,
                "dropped_reason": None,
                "is_blocklisted": bool(r.get("isBlocklisted")),
                "is_winner": False,
            }
        )
    return views


def _release_views(issue_id: int, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        candidates,
        key=lambda c: (
            bool(c.get("dropped_reason") or c.get("is_blocklisted")),
            not c.get("is_winner"),
            -(c.get("final_score") or c.get("python_score") or 0),
        ),
    )
    views = []
    for c in ordered[:_MAX_RESULTS]:
        protocol = c.get("protocol") or ""
        token = _grab_token(
            {"issueId": issue_id},
            title=c.get("title") or "",
            download_url=c.get("download_url") or "",
            guid=c.get("guid") or "",
            protocol=protocol,
        )
        views.append(
            {
                "token": token,
                "title": c.get("title") or "",
                "indexer": c.get("indexer") or "",
                "protocol": protocol,
                "size": c.get("size") or 0,
                "age": c.get("age"),
                "seeders": c.get("seeders"),
                "language": c.get("language"),
                "score": round(c.get("final_score") or c.get("python_score") or 0, 1),
                "ai_verdict": c.get("ai_verdict"),
                "dropped_reason": c.get("dropped_reason"),
                "is_blocklisted": bool(c.get("is_blocklisted")),
                "is_winner": bool(c.get("is_winner")),
            }
        )
    return views


def _relay(upstream: requests.Response) -> Iterator[bytes]:
    try:
        yield from upstream.iter_content(_CHUNK)
    finally:
        upstream.close()


def _file_name(upstream: requests.Response, issue_id: int) -> str:
    """Pressarr's file name, reduced to a bare name."""
    _, options = parse_options_header(upstream.headers.get("Content-Disposition", ""))
    name = re.split(r"[/\\]", options.get("filename", ""))[-1]
    name = "".join(ch for ch in name if ch.isprintable()).lstrip(".")
    return name or f"magazine-issue-{issue_id}.pdf"


def register_magazines_routes(app: Flask) -> None:
    """Register the magazine routes. Reading needs a login; search and grab need an admin."""

    def _guard(
        *, admin: bool
    ) -> Callable[[Callable[..., ResponseReturnValue]], Callable[..., ResponseReturnValue]]:
        def wrap(f: Callable[..., ResponseReturnValue]) -> Callable[..., ResponseReturnValue]:
            @wraps(f)
            def decorated(*args: Any, **kwargs: Any) -> ResponseReturnValue:
                if load_active_auth_mode() != "none":
                    if "user_id" not in session:
                        return jsonify({"error": "Authentication required"}), 401
                    if admin and not session.get("is_admin", False):
                        return jsonify({"error": "Admin access required"}), 403
                url = configured_url()
                if not url:
                    return jsonify({"error": _NOT_CONFIGURED}), 503
                try:
                    return f(PressarrClient(url), *args, **kwargs)
                except PressarrError as exc:
                    logger.warning("magazines: %s", exc)
                    if exc.status == 404:
                        return jsonify({"error": _NOT_FOUND}), 404
                    return jsonify({"error": _UNAVAILABLE}), 502

            return decorated

        return wrap

    @app.route("/api/magazines", methods=["GET"])
    @_guard(admin=False)
    def magazines_list(client: PressarrClient) -> ResponseReturnValue:
        return jsonify({"magazines": [_magazine_view(m) for m in client.magazines()]})

    @app.route("/api/magazines/search", methods=["GET"])
    @_guard(admin=False)
    def magazines_find(client: PressarrClient) -> ResponseReturnValue:
        query = " ".join(request.args.get("q", "").split())
        if not query or len(query) > _MAX_QUERY:
            return jsonify({"error": "Type the name of a magazine"}), 400
        tracked = client.magazines()
        try:
            found = client.lookup(query)
        except PressarrError as exc:
            # The lookup only improves the name; the indexers can be searched without it.
            logger.warning("magazines: title lookup failed: %s", exc)
            found = []
        titles = search.magazine_titles(query, tracked, found)
        magazine = search.filing_title(query, titles)
        releases = client.search_releases(search.search_terms(query, magazine))
        matched, other = search.split_releases(magazine["title"], releases)
        admin = load_active_auth_mode() == "none" or bool(session.get("is_admin", False))
        return jsonify(
            {
                "titles": [
                    {k: t[k] for k in ("title", "magazine_id", "publisher", "frequency")}
                    for t in titles
                ],
                "magazine": {k: magazine[k] for k in ("title", "magazine_id")},
                "results": _search_views(magazine, matched, admin=admin),
                "other": _search_views(magazine, other, admin=admin),
            }
        )

    @app.route("/api/magazines/<int:magazine_id>/issues", methods=["GET"])
    @_guard(admin=False)
    def magazines_issues(client: PressarrClient, magazine_id: int) -> ResponseReturnValue:
        issues = sorted(client.issues(magazine_id), key=_issue_order, reverse=True)
        return jsonify({"issues": [_issue_view(i) for i in issues]})

    def _cover(upstream: requests.Response) -> ResponseReturnValue:
        content_type = upstream.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if content_type not in _COVER_TYPES:
            upstream.close()
            return jsonify({"error": _NOT_FOUND}), 404
        return Response(
            _relay(upstream),
            content_type=content_type,
            headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )

    @app.route("/api/magazines/<int:magazine_id>/cover", methods=["GET"])
    @_guard(admin=False)
    def magazines_cover(client: PressarrClient, magazine_id: int) -> ResponseReturnValue:
        return _cover(client.magazine_cover(magazine_id))

    @app.route("/api/magazines/issues/<int:issue_id>/cover", methods=["GET"])
    @_guard(admin=False)
    def magazines_issue_cover(client: PressarrClient, issue_id: int) -> ResponseReturnValue:
        return _cover(client.issue_cover(issue_id))

    @app.route("/api/magazines/issues/<int:issue_id>/file", methods=["GET"])
    @_guard(admin=False)
    def magazines_issue_file(client: PressarrClient, issue_id: int) -> ResponseReturnValue:
        upstream = client.issue_file(issue_id)
        response = Response(_relay(upstream), content_type="application/octet-stream")
        response.headers.set(
            "Content-Disposition", "attachment", filename=_file_name(upstream, issue_id)
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        length = upstream.headers.get("Content-Length")
        if length and length.isdigit() and "Content-Encoding" not in upstream.headers:
            response.headers["Content-Length"] = length
        return response

    @app.route("/api/magazines/issues/<int:issue_id>/search", methods=["POST"])
    @_guard(admin=True)
    def magazines_search(client: PressarrClient, issue_id: int) -> ResponseReturnValue:
        result = client.search_issue(issue_id)
        grabbed = result.get("auto_grab_attempted") and result.get("auto_grab_success")
        return jsonify(
            {
                "results": _release_views(issue_id, result.get("candidates") or []),
                "indexer_error_count": len(result.get("indexer_errors") or []),
                "auto_grabbed": result.get("winner_title") if grabbed else None,
            }
        )

    @app.route("/api/magazines/grab", methods=["POST"])
    @_guard(admin=True)
    def magazines_grab(client: PressarrClient) -> ResponseReturnValue:
        body = request.get_json(silent=True)
        token = body.get("token") if isinstance(body, dict) else None
        payload = _recall(token) if isinstance(token, str) else None
        if payload is None:
            return jsonify({"error": _EXPIRED}), 410
        grab = dict(payload)
        magazine = grab.pop("magazine", None)
        if magazine is not None and grab.get("magazineId") is None:
            grab["magazineId"] = search.ensure_magazine(client, magazine)
        result = client.grab(grab)
        if not result.get("downloadId"):
            logger.warning("magazines: Pressarr started no download for %r", grab.get("title"))
            return jsonify({"error": _GRAB_FAILED}), 502
        _releases.pop(str(token), None)
        return jsonify({"success": True})
