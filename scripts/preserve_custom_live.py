#!/usr/bin/env python3
"""Carry the last published custom-live files across other full-site Pages deploys."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_custom_live import _normalized_channel_url  # noqa: E402

PAGES_BASE = "https://hnnwb.github.io/tvapi_plus/"
FILES = ("custom-live.m3u", "custom-live.txt", "custom-live-status.json")
MAX_FILE_BYTES = 16 * 1024 * 1024


def fetch(name: str) -> bytes | None:
    # Avoid a CDN cache serving a previous generation after a newer deployment won the lock.
    url = PAGES_BASE + name + "?preserve=" + str(time.time_ns())
    request = urllib.request.Request(url, headers={"User-Agent": "tvapi-plus-live-preserver/1.0", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status != 200:
                raise RuntimeError(f"Pages returned HTTP {response.status} for {name}")
            data = response.read(MAX_FILE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise RuntimeError(f"Pages returned HTTP {exc.code} for {name}") from exc
    if len(data) > MAX_FILE_BYTES:
        raise RuntimeError(f"published {name} exceeds the preservation size limit")
    return data


def validate(m3u: bytes, txt: bytes, status_bytes: bytes) -> dict:
    try:
        status = json.loads(status_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("published custom-live status is invalid JSON") from exc
    expected = status.get("published_channel_count")
    if not isinstance(expected, int) or expected < 1:
        raise RuntimeError("published custom-live status has no valid channel count")
    hashes = status.get("playlist_sha256")
    if not isinstance(hashes, dict):
        raise RuntimeError("published custom-live status has no playlist checksums")
    if hashes.get("custom-live.m3u") != hashlib.sha256(m3u).hexdigest() or hashes.get("custom-live.txt") != hashlib.sha256(txt).hexdigest():
        raise RuntimeError("published playlist bytes do not match their checksums")
    m3u_lines = m3u.decode("utf-8").splitlines()
    m3u_rows = [i for i, line in enumerate(m3u_lines) if line.startswith("#EXTINF:")]
    if len(m3u_rows) != expected:
        raise RuntimeError("published M3U count does not match its status")
    for i in m3u_rows:
        if i + 1 >= len(m3u_lines) or not m3u_lines[i + 1].startswith(("http://", "https://")):
            raise RuntimeError("published M3U contains an invalid channel row")
    txt_lines = txt.decode("utf-8").splitlines()
    txt_rows = [line for line in txt_lines if line.strip() and not line.rstrip().endswith(",#genre#")]
    if len(txt_rows) != expected:
        raise RuntimeError("published TXT count does not match its status")
    m3u_urls = [_normalized_channel_url(m3u_lines[i + 1]) for i in m3u_rows]
    txt_urls = []
    for line in txt_rows:
        if "," not in line:
            raise RuntimeError("published TXT contains a malformed channel row")
        txt_urls.append(_normalized_channel_url(line.split(",", 1)[1].strip()))
    if len(set(m3u_urls)) != expected or len(set(txt_urls)) != expected:
        raise RuntimeError("published custom-live playlist contains duplicate endpoints")
    if set(m3u_urls) != set(txt_urls):
        raise RuntimeError("published M3U and TXT endpoints do not match")
    return status


def preserve(site_dir: Path) -> bool:
    values = [fetch(name) for name in FILES]
    if all(value is None for value in values):
        print("No previous custom-live publication found; nothing to preserve")
        return False
    if any(value is None for value in values):
        raise RuntimeError("existing custom-live publication is incomplete; refusing to deploy a site that could erase it")
    m3u, txt, status_bytes = values
    status = validate(m3u, txt, status_bytes)
    site_dir.mkdir(parents=True, exist_ok=True)
    for name, data in zip(FILES, values):
        (site_dir / name).write_bytes(data)
    print(f"Preserved prior custom-live playlist ({status['published_channel_count']} channels)")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        preserve(args.site_dir)
    except (OSError, RuntimeError, urllib.error.URLError) as exc:
        print(f"Could not preserve existing custom-live Pages files: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
