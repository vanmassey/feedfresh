import contextlib
import datetime as dt
import io
import json
import unittest
import urllib.error
from unittest import mock

from feedfresh.cli import main as cli_main
from feedfresh.core import FeedError, _parse_json_feed, _parse_rss_date, _parse_xml_feed, fetch, inspect_feed, parse_duration


NOW = dt.datetime(2026, 12, 6, tzinfo=dt.timezone.utc)

RSS = b'''<?xml version="1.0"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel><title>Example RSS</title>
    <item><title>Recent item</title><dc:date>2026-12-05T00:00:00Z</dc:date></item>
    <item><title>Old item</title><pubDate>Mon, 01 Dec 2025 00:00:00 GMT</pubDate></item>
  </channel>
</rss>'''

ATOM = b'''<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Example Atom</title>
  <entry><title>Recent item</title><published>2026-12-05T12:00:00Z</published></entry>
</feed>'''

JSON_FEED = b'''{
  "version": "https://jsonfeed.org/version/1.1",
  "title": "Example JSON Feed",
  "items": [{"id": "one", "title": "Recent item", "date_published": "2026-12-05T18:00:00Z"}]
}'''


class DurationTests(unittest.TestCase):
    def test_parses_supported_units(self):
        self.assertEqual(parse_duration("30m"), 1800)
        self.assertEqual(parse_duration("2d"), 172800)
        self.assertEqual(parse_duration("1W"), 604800)

    def test_rejects_unrecognised_duration(self):
        with self.assertRaises(FeedError):
            parse_duration("two days")


class FeedParserTests(unittest.TestCase):
    def test_parses_rss_and_dc_date(self):
        feed = _parse_xml_feed(RSS)
        self.assertEqual(feed["format"], "RSS")
        self.assertEqual(feed["title"], "Example RSS")
        self.assertEqual(feed["items"][0]["date"], dt.datetime(2026, 12, 5, tzinfo=dt.timezone.utc))

    def test_parses_atom_namespaces_and_published_date(self):
        feed = _parse_xml_feed(ATOM)
        self.assertEqual(feed["format"], "Atom")
        self.assertEqual(feed["items"][0]["title"], "Recent item")
        self.assertIsNotNone(feed["items"][0]["date"])

    def test_parses_json_feed(self):
        feed = _parse_json_feed(JSON_FEED)
        self.assertEqual(feed["format"], "JSON Feed")
        self.assertEqual(feed["title"], "Example JSON Feed")
        self.assertEqual(feed["items"][0]["title"], "Recent item")

    def test_rejects_xml_entities(self):
        with self.assertRaisesRegex(FeedError, "DOCTYPE"):
            _parse_xml_feed(b'<!DOCTYPE feed [<!ENTITY x "bad">]><rss/>')

    def test_rejects_unrecognised_xml(self):
        with self.assertRaisesRegex(FeedError, "not an Atom or RSS"):
            _parse_xml_feed(b"<html/>")

    def test_rss_date_accepts_iso8601_fallback(self):
        self.assertEqual(_parse_rss_date("2026-12-05T00:00:00Z"), dt.datetime(2026, 12, 5, tzinfo=dt.timezone.utc))


class FreshnessTests(unittest.TestCase):
    def test_reports_latest_dated_item_as_fresh(self):
        with mock.patch("feedfresh.core.fetch", return_value=(RSS, 200)):
            result = inspect_feed("https://example.com/feed.xml", 172800, now=NOW)
        self.assertTrue(result["ok"])
        self.assertEqual(result["latest_title"], "Recent item")
        self.assertEqual(result["item_count"], 2)
        self.assertEqual(result["age_seconds"], 86400)

    def test_reports_stale_feed(self):
        with mock.patch("feedfresh.core.fetch", return_value=(ATOM, 200)):
            result = inspect_feed("https://example.com/feed.xml", 3600, now=NOW)
        self.assertFalse(result["ok"])

    def test_rejects_feed_without_items(self):
        empty = b'<rss version="2.0"><channel><title>Empty</title></channel></rss>'
        with mock.patch("feedfresh.core.fetch", return_value=(empty, 200)):
            with self.assertRaisesRegex(FeedError, "no items"):
                inspect_feed("https://example.com/feed.xml", 3600, now=NOW)

    def test_refuses_non_http_urls(self):
        for url in ("file:///etc/passwd", "ftp://example.com/feed", "http:///missing-host"):
            with self.subTest(url=url), self.assertRaisesRegex(FeedError, "http:// or https://"):
                fetch(url)

    def test_fetch_reads_at_most_one_byte_over_limit(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size):
                self.requested = size
                return b"x" * size
        response = Response()
        with mock.patch("feedfresh.core.urllib.request.urlopen", return_value=response):
            with self.assertRaisesRegex(FeedError, "10 MiB limit"):
                fetch("https://example.com/feed")
        self.assertEqual(response.requested, 10 * 1024 * 1024 + 1)

    def test_fetch_reports_http_errors_without_response_body(self):
        error = urllib.error.HTTPError("https://example.com/feed", 503, "Unavailable", {}, None)
        with mock.patch("feedfresh.core.urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(FeedError, "HTTP 503"):
                fetch("https://example.com/feed")

    def test_fetch_reports_url_and_timeout_errors(self):
        with mock.patch("feedfresh.core.urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaisesRegex(FeedError, "could not fetch feed"):
                fetch("https://example.com/feed")
        with mock.patch("feedfresh.core.urllib.request.urlopen", side_effect=TimeoutError()):
            with self.assertRaisesRegex(FeedError, "timed out after 15 seconds"):
                fetch("https://example.com/feed")


class CliTests(unittest.TestCase):
    def test_json_output_and_success_exit_code(self):
        result = {
            "ok": True, "url": "https://example.com/feed.xml", "status_code": 200,
            "format": "Atom", "title": "Example", "item_count": 1,
            "latest_title": "Recent", "latest_date": "2026-12-05T00:00:00Z",
            "age_seconds": 86400, "max_age_seconds": 172800,
        }
        output = io.StringIO()
        with mock.patch("feedfresh.cli.inspect_feed", return_value=result), contextlib.redirect_stdout(output):
            status = cli_main(["https://example.com/feed.xml", "--json"])
        self.assertEqual(status, 0)
        self.assertTrue(json.loads(output.getvalue())["ok"])

    def test_stale_feed_returns_exit_code_one(self):
        result = {"ok": False, "url": "https://example.com/feed.xml", "status_code": 200,
                  "format": "RSS", "title": "Example", "item_count": 1,
                  "latest_title": "Old", "latest_date": "2025-12-01T00:00:00Z",
                  "age_seconds": 100000, "max_age_seconds": 3600}
        output = io.StringIO()
        with mock.patch("feedfresh.cli.inspect_feed", return_value=result), contextlib.redirect_stdout(output):
            status = cli_main(["https://example.com/feed.xml"])
        self.assertEqual(status, 1)
        self.assertIn("STALE", output.getvalue())


if __name__ == "__main__":
    unittest.main()
