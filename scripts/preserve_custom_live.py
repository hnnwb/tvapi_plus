#!/usr/bin/env python3
"""Carry the last published custom-live files across other full-site Pages deploys."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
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
MAX_FILE_BYTES = 16 * 1024 * 1024


def files_for(prefix: str) -> tuple[str, str, str]:
    """Return the (m3u, txt, status) public filenames for a prefix."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", prefix):
        raise ValueError("public playlist prefix contains unsupported characters")
    return f"{prefix}.m3u", f"{prefix}.txt", f"{prefix}-status.json"


# Public playlist groups carried across unrelated Pages deploys. ``custom-live``
# remains supported as a legacy prefix for callers that request it explicitly.
DEFAULT_PREFIXES = ("daily-live", "my-live")
# Backwards-compatible alias used by reclassify and legacy callers/tests.
FILES = files_for("custom-live")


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


def validate(m3u: bytes, txt: bytes, status_bytes: bytes, prefix: str = "custom-live") -> dict:
    m3u_name, txt_name, _ = files_for(prefix)
    try:
        status = json.loads(status_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"published {prefix} status is invalid JSON") from exc
    expected = status.get("published_channel_count", status.get("channel_count"))
    if not isinstance(expected, int) or isinstance(expected, bool) or expected < 1:
        raise RuntimeError(f"published {prefix} status has no valid channel count")
    hashes = status.get("playlist_sha256")
    if not isinstance(hashes, dict):
        raise RuntimeError(f"published {prefix} status has no playlist checksums")
    if hashes.get(m3u_name) != hashlib.sha256(m3u).hexdigest() or hashes.get(txt_name) != hashlib.sha256(txt).hexdigest():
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
        # The field after the channel name is the primary URL. Some sources
        # append either a backup playlist ("url,http://...") or a multicast
        # address ("url,239.x.x.x:port") after another comma. Only a nested
        # http(s) URL is a backup to ignore; a multicast suffix is part of the
        # primary endpoint and must stay for the M3U/TXT comparison.
        pieces = [piece.strip() for piece in line.split(",")]
        url_parts = [pieces[1]]
        for piece in pieces[2:]:
            if piece.startswith(("http://", "https://")):
                break
            url_parts.append(piece)
        txt_urls.append(_normalized_channel_url(",".join(url_parts)))
    # A channel name or endpoint may legitimately appear more than once in a
    # full verification pool (several labels can share one upstream stream,
    # e.g. regional variants or quality tiers). Preservation only needs to
    # confirm the two playlists describe the same endpoint set; uniqueness is
    # a generation-time quality rule and must not block carrying a published
    # file across deploys. The checksum above already guarantees byte identity.
    if set(m3u_urls) != set(txt_urls):
        raise RuntimeError("published M3U and TXT endpoints do not match")
    return status


def preserve(site_dir: Path, prefixes: tuple[str, ...] = DEFAULT_PREFIXES) -> bool:
    preserved_any = False
    for prefix in prefixes:
        names = files_for(prefix)
        values = [fetch(name) for name in names]
        if all(value is None for value in values):
            print(f"No previous {prefix} publication found; nothing to preserve for it")
            continue
        if any(value is None for value in values):
            raise RuntimeError(f"existing {prefix} publication is incomplete; refusing to deploy a site that could erase it")
        m3u, txt, status_bytes = values
        status = validate(m3u, txt, status_bytes, prefix=prefix)
        site_dir.mkdir(parents=True, exist_ok=True)
        for name, data in zip(names, values):
            (site_dir / name).write_bytes(data)
        count = status.get("published_channel_count", status.get("channel_count"))
        print(f"Preserved prior {prefix} playlist ({count} channels)")
        preserved_any = True
    return preserved_any


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, required=True)
    parser.add_argument("--prefix", action="append", default=None,
                        help="public filename prefix to preserve (repeatable); defaults to daily-live and my-live")
    args = parser.parse_args()
    prefixes = tuple(args.prefix) if args.prefix else DEFAULT_PREFIXES
    try:
        preserve(args.site_dir, prefixes=prefixes)
    except (OSError, RuntimeError, ValueError, urllib.error.URLError) as exc:
        print(f"Could not preserve existing Pages files: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
