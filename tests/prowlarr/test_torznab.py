"""Tests for Torznab XML parsing helpers."""

from shelfmark.release_sources.prowlarr.torznab import parse_torznab_xml


def test_parse_torznab_xml_parses_basic_item():
    xml_text = """<?xml version="1.0"?>
<rss>
  <channel>
    <item>
      <title>Example Release</title>
      <guid>abc-123</guid>
      <link>https://example.com/download</link>
      <size>12345</size>
      <enclosure type="application/x-bittorrent" url="https://example.com/file.torrent" />
      <prowlarrindexer id="42">Test Indexer</prowlarrindexer>
      <newznab:attr xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"
                    name="seeders" value="10" />
      <newznab:attr xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"
                    name="peers" value="15" />
    </item>
  </channel>
</rss>
"""
    results = parse_torznab_xml(xml_text)

    assert len(results) == 1
    result = results[0]
    assert result["title"] == "Example Release"
    assert result["guid"] == "abc-123"
    assert result["indexerId"] == 42
    assert result["indexer"] == "Test Indexer"
    assert result["protocol"] == "torrent"
    assert result["seeders"] == 10
    assert result["leechers"] == 5


def test_parse_torznab_xml_rejects_entity_expansion_payload():
    xml_text = """<?xml version="1.0"?>
<!DOCTYPE foo [
  <!ENTITY xxe SYSTEM "file:///etc/passwd">
]>
<rss>
  <channel>
    <item>
      <title>&xxe;</title>
    </item>
  </channel>
</rss>
"""
    assert parse_torznab_xml(xml_text) == []


# nZEDb-style feed item (DrunkenSlug and others): no <size> element, the size comes as a
# newznab:attr and as the enclosure length, and the category as a human label plus an attr.
_NZEDB_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/">
  <channel>
    <item>
      <title>Jane Author - A Novel (retail) (epub)</title>
      <guid isPermaLink="true">https://indexer.example/details/abc</guid>
      <link>https://indexer.example/getnzb/abc.nzb&amp;i=1&amp;r=KEY</link>
      <category>Books &gt; Ebook</category>
      <enclosure url="https://indexer.example/getnzb/abc.nzb&amp;i=1&amp;r=KEY"
                 length="94919919" type="application/x-nzb"/>
      {attrs}
    </item>
  </channel>
</rss>
"""


def _nzedb(attrs: str) -> dict:
    results = parse_torznab_xml(_NZEDB_FEED.format(attrs=attrs))
    assert len(results) == 1
    return results[0]


def test_parse_torznab_xml_reads_size_from_the_newznab_attr():
    result = _nzedb(
        '<newznab:attr name="category" value="7020"/><newznab:attr name="size" value="1234"/>'
    )
    assert result["size"] == 1234


def test_parse_torznab_xml_falls_back_to_the_enclosure_length_for_size():
    result = _nzedb('<newznab:attr name="category" value="7020"/>')
    assert result["size"] == 94919919


def test_parse_torznab_xml_prefers_the_size_element():
    xml_text = """<?xml version="1.0"?>
<rss xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel><item>
  <title>T</title><size>12345</size>
  <enclosure url="https://x/y.nzb" length="999" type="application/x-nzb"/>
  <newznab:attr name="size" value="777"/>
</item></channel></rss>"""
    assert parse_torznab_xml(xml_text)[0]["size"] == 12345


def test_parse_torznab_xml_reads_categories_from_the_attrs_not_the_label():
    result = _nzedb('<newznab:attr name="category" value="7020"/>')
    assert result["categories"] == [7020]


def test_parse_torznab_xml_keeps_every_category_attr_once():
    xml_text = """<?xml version="1.0"?>
<rss xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel><item>
  <title>T</title><category>7020</category><category>Books &gt; Ebook</category>
  <newznab:attr name="category" value="7000"/>
  <newznab:attr name="category" value="7020"/>
</item></channel></rss>"""
    assert parse_torznab_xml(xml_text)[0]["categories"] == [7020, 7000]


def test_parse_torznab_xml_keeps_the_extended_usenet_attrs():
    result = _nzedb(
        '<newznab:attr name="category" value="7020"/>'
        '<newznab:attr name="files" value="15"/>'
        '<newznab:attr name="grabs" value="391"/>'
        '<newznab:attr name="password" value="0"/>'
    )
    assert result["files"] == 15
    assert result["grabs"] == 391
    assert result["torznabAttrs"]["password"] == "0"
