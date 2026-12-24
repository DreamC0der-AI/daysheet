#!/usr/bin/env python3
"""Save the day's photos in site/photos/<date>/, so the site shows its own copies.

    python3 save_photos.py                    # newest briefing we have
    python3 save_photos.py path/to/briefing.md

Photos already saved are skipped. One that can't be saved is not a problem:
build.py then links to it on Wikimedia. Only the standard library is needed.
"""

import argparse
import sys
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from build import ROOT, add_pictures, newest_briefing, parse, photo_files

# Wikimedia allows 10 requests a minute from scripts that give no contact details.
SECONDS_BETWEEN = 6.5
MAX_BYTES = 3_000_000
IMAGE_STARTS = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")


class Downloader:
    """Fetch one photo at a time, at the pace Wikimedia allows."""

    def __init__(self) -> None:
        self.ready_at = 0.0

    def fetch(self, url: str) -> bytes:
        for attempt in range(2):
            time.sleep(max(0.0, self.ready_at - time.monotonic()))
            self.ready_at = time.monotonic() + SECONDS_BETWEEN
            try:
                request = Request(url, headers={"User-Agent": "news-page-builder/1.0"})
                with urlopen(request, timeout=30) as response:
                    data = response.read(MAX_BYTES + 1)
                    expected = response.headers.get("Content-Length", "")
                break
            except HTTPError as error:
                if error.code != 429 or attempt:
                    raise
                wait = error.headers.get("Retry-After", "")
                self.ready_at = time.monotonic() + min(int(wait) if wait.isdigit() else 30, 120)
        if len(data) > MAX_BYTES:
            raise ValueError("file is too large")
        if expected.isdigit() and len(data) != int(expected):
            raise ValueError("download was cut short")
        if not data.startswith(IMAGE_STARTS):
            raise ValueError("not a photo")
        return data


def save(downloader: Downloader, files: list[tuple[str, Path]]) -> Path | None:
    """Save the first version that works, best first."""
    for url, path in files:
        if path.exists():
            return path
        try:
            data = downloader.fetch(url)
        except (OSError, HTTPException, ValueError) as error:
            print(f"  couldn't save {path.name}: {error}", file=sys.stderr)
            continue
        # Written under another name first, so a stopped run never leaves half a photo.
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".part")
        partial.write_bytes(data)
        partial.replace(path)
        return path
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Save the day's photos with the site.")
    parser.add_argument("briefing", nargs="?", type=Path)
    source = parser.parse_args().briefing or newest_briefing()
    if source is None:
        raise SystemExit("No briefing found, so there are no photos to save")

    edition = parse(source.read_text(encoding="utf-8"), source.name)
    add_pictures(edition)
    stories = [story for group in edition.groups for story in group.stories]
    downloader = Downloader()
    wanted = [
        photo_files(edition.day, story.picture, lead=i == 0)
        for i, story in enumerate(stories)
        if story.picture
    ]
    saved = [path for files in wanted if (path := save(downloader, files))]
    size = sum(path.stat().st_size for path in saved) / 1_000_000
    folder = (ROOT / "site" / "photos" / edition.day.isoformat()).relative_to(ROOT)
    print(f"{len(saved)} of {len(wanted)} photos saved, {size:.1f} MB -> {folder}")


if __name__ == "__main__":
    main()
