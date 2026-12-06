# feedfresh

[![Tests](https://github.com/vanmassey/feedfresh/actions/workflows/tests.yml/badge.svg)](https://github.com/vanmassey/feedfresh/actions/workflows/tests.yml)

Check whether an RSS, Atom, or JSON Feed is still publishing. `feedfresh` reports the age of its newest dated item as a simple Python CLI, with no runtime dependencies.

## Example

```console
$ feedfresh https://example.com/feed.xml --max-age 2d
FRESH: Example blog
Format: Atom | HTTP 200 | 24 item(s)
Newest: 2026-12-05T15:30:00Z — A practical note
Age: 1d 4h | threshold: 2d
```

It exits with `0` when fresh, `1` when the newest item is older than the threshold, and `2` if it could not fetch or read the feed. That makes it easy to use in a scheduled check:

```sh
feedfresh https://example.com/feed.xml --max-age 3d --json
```

JSON output has a stable, compact shape for scripts:

```json
{"ok":true,"url":"https://example.com/feed.xml","status_code":200,"format":"Atom","title":"Example blog","item_count":24,"latest_title":"A practical note","latest_date":"2026-12-05T15:30:00Z","age_seconds":102000,"max_age_seconds":172800}
```

## Install

Requires Python 3.9 or newer. Runtime dependencies are all in the Python standard library.

```sh
python -m pip install .
```

## Supported formats

- RSS 2.0 (`pubDate`, with a `dc:date` fallback)
- Atom (`updated`, with a `published` fallback)
- JSON Feed 1.x (`date_modified`, with a `date_published` fallback)

`feedfresh` uses the newest usable item date rather than the feed-level build date. A feed with no items or no dated items returns an error, since it cannot give a meaningful freshness result. It fetches at most 10 MiB and rejects XML documents containing a DTD or entity declaration.

## Tests

Run the automated tests with Python's standard library:

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
```

## License

MIT. See [LICENSE](LICENSE).
