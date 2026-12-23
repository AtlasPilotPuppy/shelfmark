"""Magazines Pressarr may not track yet: which title is meant, which releases are its issues,
and adding the title to Pressarr when one of them is grabbed.
"""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING, Any

from shelfmark.core.text_match import fold
from shelfmark.pressarr.client import PressarrError

if TYPE_CHECKING:
    from shelfmark.pressarr.client import PressarrClient

_MAX_TITLES = 8
_ENGLISH = {"", "unknown", "en", "eng", "english"}
_FREQUENCIES = {"daily", "weekly", "biweekly", "monthly", "bimonthly", "quarterly", "annual"}

_MONTH_NAMES = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]
_MONTHS = {name: number for number, name in enumerate(_MONTH_NAMES, 1)}
_MONTHS |= {name[:3]: number for name, number in _MONTHS.items()} | {"sept": 9}

# Words that may stand between a magazine's name and the date of an issue.
_EDITION_WORDS = frozenset(
    [
        "usa",
        "us",
        "uk",
        "india",
        "australia",
        "canada",
        "asia",
        "europe",
        "european",
        "continental",
        "south",
        "north",
        "africa",
        "america",
        "middle",
        "east",
        "new",
        "zealand",
        "international",
        "edition",
        "editions",
        "truepdf",
        "pdf",
        "magazine",
        "issue",
        "no",
        "nr",
        "vol",
        "weekly",
        "monthly",
        "daily",
        "weekend",
        "full",
        "year",
        "yearbook",
        "special",
        "holiday",
        "spring",
        "summer",
        "autumn",
        "fall",
        "winter",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]
)
_FOREIGN_WORDS = frozenset(
    [
        "german",
        "germany",
        "deutsch",
        "deutschland",
        "dutch",
        "nederland",
        "italian",
        "italiano",
        "italia",
        "spanish",
        "espanol",
        "french",
        "francais",
        "polish",
        "portuguese",
        "russian",
        "hindi",
        "turkish",
        "chinese",
        "japanese",
    ]
)
_AUDIO_WORDS = frozenset({"mp3", "m4a", "m4b", "flac", "mkv", "mp4", "audiobook"})
_FILE_WORDS = frozenset({"pdf", "epub"})
# One file of a multi-file posting, or a picture of the cover: not the issue itself.
_FRAGMENT_WORDS = frozenset({"par2", "rar", "jpg", "nfo", "sfv"})

_NUMBER = re.compile(r"(\d+)(?:st|nd|rd|th)?")
_YEAR = re.compile(r"(?:19|20)\d\d")
# Posting counters ("[29/66]", "N:/NZB [1/5] -") and quotes in front of a Usenet subject.
_POSTING_PREFIX = re.compile(r'^(?:[^"\[\]]{0,20}\[\d+/\d+\])?[\s\-"]*')
# "[Name-date] - Name-date": the same name twice.
_REPEATED = re.compile(r"^\[([^\]]+)\]\s*-\s*")


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text).replace("&", " and "))


def _short_name(title: str) -> str:
    """The title without its subtitle or author statement."""
    return re.split(r"\s+[:/]\s+|:\s+", title, maxsplit=1)[0].strip()


def _key(title: str) -> list[str]:
    words = _words(_short_name(title))
    return words[1:] if len(words) > 1 and words[0] == "the" else words


def _release_words(title: str) -> list[str]:
    title = _POSTING_PREFIX.sub("", html.unescape(title), count=1)
    repeated = _REPEATED.match(title)
    words = _words(repeated.group(1) if repeated else title)
    while words[:1] in (["the"], ["magazine"]):
        words = words[1:]
    return words


def _is_date_word(word: str) -> bool:
    return word in _MONTHS or _NUMBER.fullmatch(word) is not None


def _is_issue_of(name: list[str], words: list[str]) -> bool:
    if not name or words[: len(name)] != name:
        return False
    rest = words[len(name) :]
    if _FOREIGN_WORDS.intersection(rest) or _FRAGMENT_WORDS.intersection(rest):
        return False
    first = next((word for word in rest if word not in _EDITION_WORDS), None)
    if first is not None:
        return _is_date_word(first)
    return False


def _is_audio(words: list[str]) -> bool:
    return bool(_AUDIO_WORDS.intersection(words)) or "audio edition" in " ".join(words)


def _day_of_month(word: str) -> int:
    number = _NUMBER.fullmatch(word)
    day = int(number.group(1)) if number else 0
    return day if 1 <= day <= 31 else 0


def _issue_date(words: list[str]) -> tuple[int, int, int]:
    """(year, month, day) named by a release, with 0 for what it does not say."""
    year_at = next((i for i, word in enumerate(words) if _YEAR.fullmatch(word)), None)
    year = int(words[year_at]) if year_at is not None else 0
    month_at = next((i for i, word in enumerate(words) if word in _MONTHS), None)
    if month_at is not None:
        around = words[month_at + 1 : month_at + 2] + words[max(month_at - 1, 0) : month_at]
        day = next((d for d in map(_day_of_month, around) if d), 0)
        return year, _MONTHS[words[month_at]], day
    # "01.2027"
    before = _day_of_month(words[year_at - 1]) if year_at else 0
    return year, before if before <= len(_MONTH_NAMES) else 0, 0


def _identity(protocol: str, words: list[str]) -> tuple[str, ...]:
    return protocol, *(str(int(w)) if w.isdigit() else w for w in words if w not in _FILE_WORDS)


def split_releases(
    name: str, releases: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(issues of the magazine, everything else), newest issue first, reposts collapsed.

    Audio is left out. Nothing else is thrown away: what does not look like an issue may
    still be what was wanted.
    """
    key = _key(name)
    kept: dict[tuple[str, ...], tuple[dict[str, Any], list[str]]] = {}
    for release in releases:
        words = _release_words(release.get("title") or "")
        if _is_audio(words):
            continue
        identity = _identity(release.get("protocol") or "", words)
        best = kept.get(identity)
        if best is None or (release.get("size") or 0) > (best[0].get("size") or 0):
            kept[identity] = release, words

    ordered = sorted(
        kept.values(),
        key=lambda entry: (_issue_date(entry[1]), entry[0].get("publishDate") or ""),
        reverse=True,
    )
    matched: list[dict[str, Any]] = []
    other: list[dict[str, Any]] = []
    for release, words in ordered:
        english = str(release.get("language") or "").lower() in _ENGLISH
        (matched if english and _is_issue_of(key, words) else other).append(release)
    return matched, other


def _title(source: dict[str, Any], magazine_id: int | None) -> dict[str, Any]:
    return {
        "title": _short_name(source.get("title") or ""),
        "magazine_id": magazine_id,
        "publisher": source.get("publisher"),
        "country": source.get("country"),
        "frequency": source.get("frequency"),
        "issn": source.get("issn"),
        "cover_url": source.get("coverUrl"),
        "provider": source.get("provider"),
        "provider_id": source.get("providerId"),
    }


def magazine_titles(
    query: str, tracked: list[dict[str, Any]], found: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Titles the query may mean: tracked ones first, then the metadata lookup's.

    The lookup also returns books and foreign namesakes, so an entry needs to be English
    and either be named exactly or look like a periodical.
    """
    wanted = _key(query)
    titles = [
        _title(item, item.get("id"))
        for item in tracked
        if set(wanted) <= set(_key(item.get("title") or ""))
        or _key(item.get("title") or "") == wanted
    ]
    ranked = sorted(
        found,
        key=lambda item: (
            _key(item.get("title") or "") != wanted,
            not item.get("wikipediaUrl"),
        ),
    )
    seen = [_key(t["title"]) for t in titles]
    for item in ranked:
        key = _key(item.get("title") or "")
        periodical = item.get("frequency") or item.get("wikipediaUrl")
        if (
            str(item.get("language") or "").lower() in _ENGLISH
            and set(wanted) <= set(key)
            and (periodical or key == wanted)
            and key not in seen
        ):
            seen.append(key)
            titles.append(_title(item, None))
    return titles[:_MAX_TITLES]


def _typed_name(query: str) -> str:
    """The query as a magazine name: without a trailing date, capitalised if typed in lower case."""
    words = query.split()
    while len(words) > 1 and (_YEAR.fullmatch(words[-1]) or words[-1].lower() in _MONTHS):
        words.pop()
    name = " ".join(words)
    return name.title() if name == name.lower() else name


def filing_title(query: str, titles: list[dict[str, Any]]) -> dict[str, Any]:
    """The magazine a download for this query belongs to.

    "economist uk" and "wired 2024" name the Economist and Wired; "national geographic
    traveller" does not name National Geographic.
    """
    wanted = _key(query)
    core = [w for w in wanted if w not in _EDITION_WORDS and not _is_date_word(w)]
    for candidate in (wanted, core):
        for title in titles:
            if _key(title["title"]) == candidate:
                return title
    return {"title": _typed_name(query), "magazine_id": None}


def search_terms(query: str, magazine: dict[str, Any]) -> str:
    """What to ask the indexers: the magazine's name, unless the query narrows it further."""
    name = _short_name(magazine["title"])
    return name if _key(query) == _key(name) else query


def add_fields(magazine: dict[str, Any]) -> dict[str, Any]:
    """A title as Pressarr's "add magazine" fields, leaving out what is not known."""
    frequency = str(magazine.get("frequency") or "").lower()
    fields = {
        "title": magazine["title"],
        "publisher": magazine.get("publisher"),
        "country": magazine.get("country"),
        "issn": magazine.get("issn"),
        "coverUrl": magazine.get("cover_url"),
        "metadataProvider": magazine.get("provider"),
        "metadataProviderId": magazine.get("provider_id"),
        "frequency": frequency if frequency in _FREQUENCIES else None,
    }
    return {name: value for name, value in fields.items() if value}


def _tracked_id(client: PressarrClient, title: str) -> int | None:
    key = _key(title)
    return next((m["id"] for m in client.magazines() if _key(m.get("title") or "") == key), None)


def _default_id(items: list[dict[str, Any]]) -> int | None:
    chosen = next((i for i in items if i.get("isDefault")), items[0] if items else None)
    return chosen["id"] if chosen else None


def ensure_magazine(client: PressarrClient, magazine: dict[str, Any]) -> int:
    """The Pressarr id of this magazine, adding it unmonitored if it is new.

    Unmonitored and without a missing-issue search, so adding it never downloads anything
    on its own; only the release that was picked is grabbed.
    """
    existing = _tracked_id(client, magazine["title"])
    if existing is not None:
        return existing
    folder = _default_id(client.root_folders())
    profile = _default_id(client.quality_profiles())
    if folder is None or profile is None:
        msg = "Pressarr has no root folder or quality profile"
        raise PressarrError(msg)
    fields = magazine | {
        "monitored": False,
        "searchForMissingIssues": False,
        "rootFolderId": folder,
        "qualityProfileId": profile,
    }
    try:
        return int(client.add_magazine(fields)["id"])
    except PressarrError as exc:
        # Someone else added it since we looked.
        if exc.status != 409:
            raise
        existing = _tracked_id(client, magazine["title"])
        if existing is None:
            raise
        return existing
