from unittest.mock import MagicMock

import pytest

from shelfmark.pressarr import search
from shelfmark.pressarr.client import PressarrClient, PressarrError


def _release(title, **overrides):
    release = {
        "guid": title,
        "title": title,
        "protocol": "usenet",
        "size": 100,
        "language": "unknown",
        "publishDate": "2026-12-01T00:00:00",
    }
    return release | overrides


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("National Geographic", "National Geographic UK - 01.2027.pdf -- Enjoy to be going on"),
        ("National Geographic", "National_Geographic_-_1.2027"),
        ("National Geographic", '[29/66] "National_Geographic_-_1.2027.pdf"'),
        ("National Geographic", "National Geographic - 12.2026_BCZ2.0_BZLC"),
        ("National Geographic", "National Geographic Magazine April 2026"),
        ("The Economist", "The_Economist_Continental_Europe_Edition_-_24-30_October_2026.pdf"),
        ("The Economist", "[The.Economist.UK-22.October.2016] - The.Economist.UK-22.October.2016"),
        ("Economist", "The.Economist.22ND.August.28TH.TruePDF-August.2015"),
        ("Wired", "Wired USA - November - December 2026"),
        ("Wired", "Wired USA - Full Year 2026 Collection"),
        ("Wall Street Journal", "Wall Street Journal Tuesday December 22, 2026"),
        ("India Today", "India Today - 20 November 2026"),
        ("People", '[39/66] "People_USA_-_Yearbook_2026.pdf"'),
        ("Rock & ice : the world's climbing magazine", "Rock.and.Ice-May.2019"),
        ("India Today", "[MAGAZINE]..India.Today.TruePDF-19.September.2016.pdf"),
        ("India Today", "India Today &ndash; October 17, 2022"),
    ],
)
def test_issues_of_the_magazine_are_recognised(name, title):
    matched, other = search.split_releases(name, [_release(title)])
    assert [r["title"] for r in matched] == [title]
    assert other == []


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("National Geographic", "National Geographic Traveller UK - January-February 2027"),
        ("National Geographic", "National_Geographic_History_-_Nr.23_2026"),
        ("National Geographic", "National.Geographic.No.01.2027.DUTCH.HYBRiD.MAGAZiNE.eBook"),
        ("National Geographic", "National Geographic Magazin April No 04 2025"),
        ("National Geographic", "Viajes.National.Geographic.No.322.2027.SPANiSH"),
        (
            "The Economist",
            "[The.Economist.Intelligence.Unit.2017] - The.Economist.Intelligence.Unit",
        ),
        ("Wired", "Vivien.Jackson.Wanted.and.Wired.2017.RETAiL.EPUB.eBook-NODE"),
        ("Wired", "Wired For Peace.2026.RETAIL.EPUB.eBook-CTO"),
        ("People", "People Will Talk (epub)"),
        ("People", "01-partygreser-people_are-75c2ba68"),
        ("Climbing", "Gripped.The.Climbing.Magazine.June-July.2026"),
        ("The Economist", '[03/36] "The_Economist_USA_-_April_19_2025.part03.rar"'),
        ("People", 'People.USA.2024-02-05 [7/7] - "People.USA.2024-02-05.vol15+04.par2"'),
        ("People", "People - Vol. 99 No. 25 [19 Jun 2023] (TruePDF).jpg"),
    ],
)
def test_other_titles_are_kept_apart(name, title):
    matched, other = search.split_releases(name, [_release(title)])
    assert matched == []
    assert [r["title"] for r in other] == [title]


def test_a_release_in_another_language_is_kept_apart():
    matched, other = search.split_releases(
        "Wired", [_release("Wired - 01.2027", language="german")]
    )
    assert (len(matched), len(other)) == (0, 1)


@pytest.mark.parametrize(
    "title",
    [
        "The Economist Audio Edition - December 19th, 2026",
        "04-viminor-the_economist_(original_mix).mp3",
    ],
)
def test_audio_is_left_out(title):
    assert search.split_releases("The Economist", [_release(title)]) == ([], [])


def test_newest_issue_comes_first_whenever_it_was_posted():
    releases = [
        _release("Wired USA - February 2016", publishDate="2026-12-20T00:00:00"),
        _release("Wired USA - 01.2027", publishDate="2026-12-01T00:00:00"),
        _release("Wired USA - November December 2026", publishDate="2026-10-21T00:00:00"),
    ]
    matched, _ = search.split_releases("Wired", releases)
    assert [r["title"] for r in matched] == [
        "Wired USA - 01.2027",
        "Wired USA - November December 2026",
        "Wired USA - February 2016",
    ]


def test_reposts_collapse_to_the_largest_one():
    releases = [
        _release('[07/15] - "Wired USA - 01.2027.pdf"', size=10),
        _release("Wired USA - 01.2027", size=900),
        _release("Wired USA - 01.2027", size=900, protocol="torrent"),
    ]
    matched, _ = search.split_releases("Wired", releases)
    assert [(r["protocol"], r["size"]) for r in matched] == [("usenet", 900), ("torrent", 900)]


def _lookup(title, **overrides):
    return {"title": title, "language": "en", "frequency": "monthly"} | overrides


def test_titles_put_the_exact_magazine_first_and_drop_noise():
    tracked = [{"id": 5, "title": "Climbing"}]
    found = [
        _lookup("Economist", language="zh"),
        _lookup("Eastern economist / V. Balasubramanian"),
        _lookup("Economist wisdom : a book", frequency=None),
        _lookup("The Economist", frequency="weekly", wikipediaUrl="https://w/economist"),
        _lookup("El Economista", language="es"),
    ]
    titles = search.magazine_titles("economist", tracked, found)
    assert [t["title"] for t in titles] == ["The Economist", "Eastern economist"]


def test_titles_prefer_the_tracked_magazine():
    tracked = [{"id": 7, "title": "National Geographic", "publisher": "NGP"}]
    found = [_lookup("National Geographic"), _lookup("National Geographic Traveler")]
    titles = search.magazine_titles("national geographic", tracked, found)
    assert [(t["title"], t["magazine_id"]) for t in titles] == [
        ("National Geographic", 7),
        ("National Geographic Traveler", None),
    ]


@pytest.mark.parametrize("query", ["economist", "The Economist", "economist uk"])
def test_downloads_are_filed_under_the_matching_title(query):
    titles = search.magazine_titles("economist", [], [_lookup("The Economist")])
    assert search.filing_title(query, titles)["title"] == "The Economist"


def test_an_unknown_name_is_filed_as_typed():
    assert search.filing_title("gq india", []) == {"title": "Gq India", "magazine_id": None}
    assert search.filing_title("MIT Review", [])["title"] == "MIT Review"


def test_a_new_magazine_is_added_without_monitoring():
    client = MagicMock(spec=PressarrClient)
    client.magazines.return_value = [{"id": 1, "title": "People"}]
    client.root_folders.return_value = [{"id": 2, "isDefault": True}]
    client.quality_profiles.return_value = [{"id": 3, "isDefault": False}]
    client.add_magazine.return_value = {"id": 9}

    assert search.ensure_magazine(client, {"title": "Wired", "frequency": "monthly"}) == 9

    client.add_magazine.assert_called_once_with(
        {
            "title": "Wired",
            "frequency": "monthly",
            "monitored": False,
            "searchForMissingIssues": False,
            "rootFolderId": 2,
            "qualityProfileId": 3,
        }
    )


def test_a_magazine_pressarr_already_has_is_not_added_again():
    client = MagicMock(spec=PressarrClient)
    client.magazines.return_value = [{"id": 1, "title": "The Economist"}]
    assert search.ensure_magazine(client, {"title": "economist"}) == 1
    client.add_magazine.assert_not_called()


def test_without_a_library_folder_nothing_is_added():
    client = MagicMock(spec=PressarrClient)
    client.magazines.return_value = []
    client.root_folders.return_value = []
    client.quality_profiles.return_value = [{"id": 3}]
    with pytest.raises(PressarrError):
        search.ensure_magazine(client, {"title": "Wired"})
    client.add_magazine.assert_not_called()
