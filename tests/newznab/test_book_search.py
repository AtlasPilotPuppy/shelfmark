from unittest.mock import MagicMock

import pytest

from shelfmark.release_sources.newznab import api

CAPS = '<caps><searching><book-search available="yes" supportedParams="title,author,isbn"/></searching></caps>'


@pytest.fixture(autouse=True)
def _fresh_cache():
    api._BOOK_SEARCH_SUPPORT.clear()


def _client(monkeypatch, caps):
    client = api.NewznabClient("http://indexer.example", "key")
    get = MagicMock(
        side_effect=lambda params: MagicMock(text=caps if params["t"] == "caps" else "")
    )
    monkeypatch.setattr(client, "_get", get)
    return client, get


def test_book_search_sends_title_and_author(monkeypatch):
    client, get = _client(monkeypatch, CAPS)
    client.search_book("Dune", "Frank Herbert", [7000])
    client.search_book("Dune")

    sent = [call.args[0] for call in get.call_args_list]
    assert [p["t"] for p in sent] == ["caps", "book", "book"]
    assert (sent[1]["title"], sent[1]["author"], sent[1]["cat"]) == (
        "Dune",
        "Frank Herbert",
        "7000",
    )
    assert sent[2]["author"] is None
    assert "q" not in sent[1]


@pytest.mark.parametrize(
    "caps",
    [
        "<caps/>",
        '<book-search available="no" supportedParams="title"/>',
        '<book-search available="yes" supportedParams="q"/>',
    ],
)
def test_book_search_is_skipped_where_not_offered(monkeypatch, caps):
    client, get = _client(monkeypatch, caps)
    assert client.search_book("Dune") == []
    assert [call.args[0]["t"] for call in get.call_args_list] == ["caps"]
