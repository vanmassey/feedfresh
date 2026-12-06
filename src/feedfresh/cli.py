"""Command-line interface for feedfresh."""

import argparse
import json
import sys

from .core import FeedError, inspect_feed, parse_duration


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="feedfresh",
        description="Check when an RSS, Atom, or JSON Feed last published an item.",
    )
    parser.add_argument("url", help="URL of the feed to check")
    parser.add_argument("--max-age", default="48h", help="maximum age for the newest item (default: 48h; e.g. 30m, 2d)")
    parser.add_argument("--timeout", type=int, default=15, help="request timeout in seconds (default: 15)")
    parser.add_argument("--json", action="store_true", help="print a JSON result")
    args = parser.parse_args(argv)

    try:
        if args.timeout < 1:
            raise FeedError("timeout must be at least one second")
        max_age = parse_duration(args.max_age)
        result = inspect_feed(args.url, max_age, timeout=args.timeout)
    except FeedError as error:
        if args.json:
            print(json.dumps({"ok": False, "url": args.url, "error": str(error)}))
        else:
            print("feedfresh: {}".format(error), file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        state = "fresh" if result["ok"] else "stale"
        print("{}: {}".format(state.upper(), result["title"] or result["url"]))
        print("Format: {} | HTTP {} | {} item(s)".format(result["format"], result["status_code"], result["item_count"]))
        print("Newest: {} — {}".format(result["latest_date"], result["latest_title"] or "(untitled)"))
        print("Age: {} | threshold: {}".format(_human_age(result["age_seconds"]), _human_age(result["max_age_seconds"])))
    return 0 if result["ok"] else 1


def _human_age(seconds):
    if seconds < 0:
        return "{}s in the future".format(abs(seconds))
    units = ((604800, "w"), (86400, "d"), (3600, "h"), (60, "m"))
    parts = []
    remaining = seconds
    for size, label in units:
        count, remaining = divmod(remaining, size)
        if count:
            parts.append("{}{}".format(count, label))
    if remaining or not parts:
        parts.append("{}s".format(remaining))
    return " ".join(parts[:2])


if __name__ == "__main__":
    raise SystemExit(main())
