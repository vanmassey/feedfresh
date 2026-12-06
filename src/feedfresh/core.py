"""Fetch and inspect syndicated feeds without third-party dependencies."""

import datetime as dt
import email.utils
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

MAX_BYTES = 10 * 1024 * 1024
USER_AGENT = "feedfresh/0.1.0 (+https://github.com/vanmassey/feedfresh)"
_DURATION = re.compile(r"^(\d+)(s|m|h|d|w)$", re.IGNORECASE)


class FeedError(Exception):
    """An actionable problem fetching or reading a feed."""


def parse_duration(value):
    match = _DURATION.fullmatch(value.strip())
    if not match:
        raise FeedError("max-age must be a duration such as 30m, 12h, 2d, or 1w")
    amount = int(match.group(1))
    unit = match.group(2).lower()
    seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
    return amount * seconds


def fetch(url, timeout=15):
    parsed_url = urllib.parse.urlsplit(url)
    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        raise FeedError("URL must use http:// or https://")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise FeedError("feed is larger than the 10 MiB limit")
            return body, response.status
    except urllib.error.HTTPError as error:
        raise FeedError("server returned HTTP {}".format(error.code)) from error
    except urllib.error.URLError as error:
        raise FeedError("could not fetch feed: {}".format(error.reason)) from error
    except TimeoutError as error:
        raise FeedError("request timed out after {} seconds".format(timeout)) from error


def inspect_feed(url, max_age_seconds, timeout=15, now=None):
    body, status_code = fetch(url, timeout=timeout)
    stripped = body.lstrip()
    if stripped.startswith(b"{"):
        result = _parse_json_feed(body)
    elif stripped.startswith(b"<"):
        result = _parse_xml_feed(body)
    else:
        raise FeedError("response is neither XML nor JSON")

    if not result["items"]:
        raise FeedError("feed contains no items")
    dated = [item for item in result["items"] if item["date"] is not None]
    if not dated:
        raise FeedError("no item has a usable published or updated date")
    newest = max(dated, key=lambda item: item["date"])
    now = now or dt.datetime.now(dt.timezone.utc)
    age_seconds = int((now - newest["date"]).total_seconds())
    return {
        "ok": age_seconds <= max_age_seconds,
        "url": url,
        "status_code": status_code,
        "format": result["format"],
        "title": result["title"],
        "item_count": len(result["items"]),
        "latest_title": newest["title"],
        "latest_date": newest["date"].isoformat().replace("+00:00", "Z"),
        "age_seconds": age_seconds,
        "max_age_seconds": max_age_seconds,
    }


def _parse_json_feed(body):
    try:
        feed = json.loads(body.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FeedError("invalid JSON Feed: {}".format(error)) from error
    if not isinstance(feed, dict) or not isinstance(feed.get("items"), list):
        raise FeedError("JSON response is missing an items array")
    if not str(feed.get("version", "")).startswith("https://jsonfeed.org/version/"):
        raise FeedError("JSON document does not declare a supported JSON Feed version")
    items = []
    for entry in feed["items"]:
        if not isinstance(entry, dict):
            continue
        items.append({
            "title": _clean(entry.get("title")),
            "date": _parse_iso_date(entry.get("date_modified") or entry.get("date_published")),
        })
    return {"format": "JSON Feed", "title": _clean(feed.get("title")), "items": items}


def _parse_xml_feed(body):
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise FeedError("DOCTYPE and entity declarations are not accepted")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as error:
        raise FeedError("invalid XML feed: {}".format(error)) from error
    root_name = _local(root.tag).lower()
    if root_name == "feed":
        entries = [node for node in root if _local(node.tag).lower() == "entry"]
        items = [{
            "title": _child_text(node, "title"),
            "date": _parse_iso_date(_child_text(node, "updated") or _child_text(node, "published")),
        } for node in entries]
        return {"format": "Atom", "title": _child_text(root, "title"), "items": items}
    if root_name == "rss":
        channel = next((node for node in root if _local(node.tag).lower() == "channel"), None)
        if channel is None:
            raise FeedError("RSS document has no channel")
        entries = [node for node in channel if _local(node.tag).lower() == "item"]
        items = [{
            "title": _child_text(node, "title"),
            "date": _parse_rss_date(_child_text(node, "pubdate") or _child_text(node, "date")),
        } for node in entries]
        return {"format": "RSS", "title": _child_text(channel, "title"), "items": items}
    raise FeedError("XML document is not an Atom or RSS feed")


def _parse_iso_date(value):
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _parse_rss_date(value):
    if not value:
        return None
    parsed = _parse_iso_date(value)
    if parsed is not None:
        return parsed
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child_text(parent, name):
    for child in parent:
        if _local(child.tag).lower() == name.lower():
            if name.lower() == "link":
                return child.attrib.get("href") or _clean(child.text)
            return _clean(child.text)
    return None


def _clean(value):
    if value is None or not isinstance(value, (str, int, float)):
        return None
    return " ".join(str(value).split()) or None
