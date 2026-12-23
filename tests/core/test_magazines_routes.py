from unittest.mock import MagicMock, patch

import pytest
import requests
from flask import Flask

from shelfmark.core import magazines_routes
from shelfmark.pressarr.client import PressarrClient, PressarrError

LINK = "http://prowlarr:9696/1/download?apikey=SECRET&file=x"


def _upstream(content=b"data", headers=None):
    response = MagicMock()
    response.headers = headers or {}
    response.iter_content.return_value = iter([content])
    return response


@pytest.fixture
def pressarr():
    client = MagicMock(spec=PressarrClient)
    with (
        patch.object(magazines_routes, "configured_url", return_value="http://pressarr:8585"),
        patch.object(magazines_routes, "PressarrClient", return_value=client),
    ):
        magazines_routes._releases.clear()
        yield client


@pytest.fixture
def app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "test"
    magazines_routes.register_magazines_routes(app)
    with patch.object(magazines_routes, "load_active_auth_mode", return_value="builtin"):
        yield app


def _client(app, *, admin=None):
    client = app.test_client()
    if admin is not None:
        with client.session_transaction() as sess:
            sess["user_id"] = "someone"
            sess["is_admin"] = admin
    return client


def _candidate(**overrides):
    candidate = {
        "guid": "g1",
        "title": "National Geographic USA January 2027",
        "indexer": "nzb",
        "protocol": "usenet",
        "size": 100,
        "download_url": LINK,
        "final_score": 50,
    }
    return candidate | overrides


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/magazines"),
        ("get", "/api/magazines/1/issues"),
        ("get", "/api/magazines/1/cover"),
        ("get", "/api/magazines/issues/1/cover"),
        ("get", "/api/magazines/issues/1/file"),
        ("post", "/api/magazines/issues/1/search"),
        ("post", "/api/magazines/grab"),
        ("get", "/api/magazines/search?q=wired"),
    ],
)
def test_every_route_needs_a_login(app, pressarr, method, path):
    assert getattr(_client(app), method)(path).status_code == 401
    assert pressarr.mock_calls == []


@pytest.mark.parametrize("path", ["/api/magazines/issues/1/search", "/api/magazines/grab"])
def test_search_and_grab_need_an_admin(app, pressarr, path):
    assert _client(app, admin=False).post(path, json={}).status_code == 403
    assert pressarr.mock_calls == []


def test_unset_url_is_reported(app):
    with patch.object(magazines_routes, "configured_url", return_value=""):
        assert _client(app, admin=False).get("/api/magazines").status_code == 503


def test_lists_without_server_paths(app, pressarr):
    pressarr.issues.return_value = [
        {
            "id": 1,
            "year": 2026,
            "month": 12,
            "status": "available",
            "file": {"path": "/magazines/secret.pdf", "format": "pdf", "size": 5},
        },
        {"id": 2, "year": 2027, "month": 1, "status": "wanted"},
    ]
    response = _client(app, admin=False).get("/api/magazines/3/issues")
    assert [i["id"] for i in response.get_json()["issues"]] == [2, 1]
    assert b"secret" not in response.data
    pressarr.issues.assert_called_once_with(3)


def test_pressarr_errors_are_not_echoed(app, pressarr):
    pressarr.magazines.side_effect = PressarrError("internal detail apikey=SECRET")
    response = _client(app, admin=False).get("/api/magazines")
    assert response.status_code == 502
    assert b"SECRET" not in response.data


def test_search_keeps_links_on_the_server_and_grab_sends_the_protocol(app, pressarr):
    pressarr.search_issue.return_value = {
        "candidates": [
            _candidate(guid="g0", title="filtered", dropped_reason="language", final_score=99),
            _candidate(),
            _candidate(guid="g2", title="no link", download_url=None, final_score=1),
        ],
        "indexer_errors": ["http://x?apikey=SECRET failed"],
    }
    admin = _client(app, admin=True)
    response = admin.post("/api/magazines/issues/7/search")
    assert b"SECRET" not in response.data
    data = response.get_json()
    assert data["indexer_error_count"] == 1
    assert [r["title"] for r in data["results"]][-1] == "filtered"
    assert data["results"][1]["token"] is None

    pressarr.grab.return_value = {"issueId": 7, "downloadId": "abc"}
    token = data["results"][0]["token"]
    assert admin.post("/api/magazines/grab", json={"token": token}).status_code == 200
    pressarr.grab.assert_called_once_with(
        {
            "issueId": 7,
            "title": "National Geographic USA January 2027",
            "downloadUrl": LINK,
            "guid": "g1",
            "protocol": "usenet",
        }
    )
    assert admin.post("/api/magazines/grab", json={"token": token}).status_code == 410


def test_grab_refuses_unknown_tokens_and_reports_failures(app, pressarr):
    admin = _client(app, admin=True)
    for body in ({}, {"token": "nope"}, {"token": ["x"]}, ["x"]):
        assert admin.post("/api/magazines/grab", json=body).status_code == 410
    pressarr.grab.assert_not_called()

    token = magazines_routes._remember({"issueId": 1})
    pressarr.grab.return_value = {"downloadId": None, "message": "apikey=SECRET"}
    response = admin.post("/api/magazines/grab", json={"token": token})
    assert response.status_code == 502
    assert b"SECRET" not in response.data


def test_download_uses_a_bare_file_name(app, pressarr):
    pressarr.issue_file.return_value = _upstream(
        b"%PDF",
        {
            "Content-Disposition": 'attachment; filename="../../etc/NatGeo 2027-01.pdf"',
            "Content-Length": "4",
        },
    )
    response = _client(app, admin=False).get("/api/magazines/issues/5/file")
    assert response.data == b"%PDF"
    assert response.headers["Content-Disposition"] == 'attachment; filename="NatGeo 2027-01.pdf"'


def test_cover_must_be_an_image(app, pressarr):
    pressarr.issue_cover.return_value = _upstream(b"<script>", {"Content-Type": "text/html"})
    assert _client(app, admin=False).get("/api/magazines/issues/5/cover").status_code == 404
    pressarr.magazine_cover.return_value = _upstream(b"img", {"Content-Type": "image/jpeg"})
    assert _client(app, admin=False).get("/api/magazines/5/cover").data == b"img"


def test_client_does_not_follow_redirects_or_leak_the_error():
    session = MagicMock()
    session.request.return_value = MagicMock(status_code=302)
    with patch("shelfmark.pressarr.client.get_session", return_value=session):
        with pytest.raises(PressarrError):
            PressarrClient("http://pressarr:8585").magazines()
        assert session.request.call_args.kwargs["allow_redirects"] is False
        session.request.side_effect = requests.exceptions.ConnectionError("apikey=SECRET")
        with pytest.raises(PressarrError) as failure:
            PressarrClient("http://pressarr:8585").status()
    assert "SECRET" not in str(failure.value)


def _search_release(**overrides):
    release = {
        "guid": "g1",
        "title": "Wired USA - 01.2027",
        "indexer": "Prowlarr",
        "source": "nzb",
        "protocol": "usenet",
        "size": 100,
        "language": "unknown",
        "downloadUrl": LINK,
    }
    return release | overrides


@pytest.fixture
def wired(pressarr):
    pressarr.magazines.return_value = []
    pressarr.lookup.return_value = [{"title": "Wired", "language": "en", "frequency": "monthly"}]
    pressarr.search_releases.return_value = [_search_release()]
    pressarr.root_folders.return_value = [{"id": 2, "isDefault": True}]
    pressarr.quality_profiles.return_value = [{"id": 1, "isDefault": True}]
    pressarr.add_magazine.return_value = {"id": 9}
    pressarr.grab.return_value = {"downloadId": "d1"}
    return pressarr


def test_search_finds_releases_without_leaking_links(app, wired):
    response = _client(app, admin=True).get("/api/magazines/search?q=wired")
    assert response.status_code == 200
    assert b"SECRET" not in response.data
    body = response.get_json()
    assert body["magazine"] == {"title": "Wired", "magazine_id": None}
    (release,) = body["results"]
    assert (release["title"], release["indexer"]) == ("Wired USA - 01.2027", "nzb")
    assert release["token"]
    wired.search_releases.assert_called_once_with("Wired")
    wired.add_magazine.assert_not_called()
    wired.grab.assert_not_called()


def test_search_gives_no_grab_tokens_to_other_users(app, wired):
    body = _client(app, admin=False).get("/api/magazines/search?q=wired").get_json()
    assert body["results"][0]["token"] is None


@pytest.mark.parametrize("query", ["", "%20", "x" * 201])
def test_search_needs_a_sensible_query(app, wired, query):
    assert _client(app, admin=True).get(f"/api/magazines/search?q={query}").status_code == 400
    wired.search_releases.assert_not_called()


def test_search_still_works_when_the_title_lookup_fails(app, wired):
    wired.lookup.side_effect = PressarrError("down", 500)
    body = _client(app, admin=True).get("/api/magazines/search?q=wired").get_json()
    assert body["magazine"]["title"] == "Wired"
    assert len(body["results"]) == 1


def test_grabbing_a_new_magazine_adds_it_first(app, wired):
    client = _client(app, admin=True)
    token = client.get("/api/magazines/search?q=wired").get_json()["results"][0]["token"]

    assert client.post("/api/magazines/grab", json={"token": token}).status_code == 200

    assert wired.add_magazine.call_args.args[0]["monitored"] is False
    wired.grab.assert_called_once_with(
        {
            "magazineId": 9,
            "title": "Wired USA - 01.2027",
            "downloadUrl": LINK,
            "guid": "g1",
            "protocol": "usenet",
        }
    )


def test_a_failed_add_grabs_nothing(app, wired):
    wired.add_magazine.side_effect = PressarrError("no", 500)
    client = _client(app, admin=True)
    token = client.get("/api/magazines/search?q=wired").get_json()["results"][0]["token"]
    assert client.post("/api/magazines/grab", json={"token": token}).status_code == 502
    wired.grab.assert_not_called()
