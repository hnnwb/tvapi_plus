#!/usr/bin/env python3
"""Carry the published custom multi-repo VOD subscription across full-site Pages deploys."""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from site_config import PAGES_BASE
except ImportError:  # imported as scripts.<module> from the repository root
    from scripts.site_config import PAGES_BASE

MAX_FILE_BYTES = 16 * 1024 * 1024
# Strict tier constants are kept as module names for backward compatibility.
SUBSCRIPTION = "subscriptions/my-vod-multi.json"
REPO_DIR = "subscriptions/my-vod-multi-repos"
REPORT_JSON = "reports/my-vod-multi-report.json"
REPORT_MD = "reports/my-vod-multi-report.md"
# Wide tier: control-plane-passed but media-unverified. Separate paths so both
# tiers survive a full-site deploy without overwriting each other.
WIDE_SUBSCRIPTION = "subscriptions/my-vod-multi-wide.json"
WIDE_REPO_DIR = "subscriptions/my-vod-multi-wide-repos"
WIDE_REPORT_JSON = "reports/my-vod-multi-wide-report.json"
WIDE_REPORT_MD = "reports/my-vod-multi-wide-report.md"

# (subscription, repo_dir, report_json, report_md, expected_tier)
TIERS = (
    (SUBSCRIPTION, REPO_DIR, REPORT_JSON, REPORT_MD, None),
    (WIDE_SUBSCRIPTION, WIDE_REPO_DIR, WIDE_REPORT_JSON, WIDE_REPORT_MD, "wide"),
)


def fetch(name: str) -> bytes | None:
    url = PAGES_BASE + name + "?preserve=" + str(time.time_ns())
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "tvapi-plus-vod-preserver/1.0", "Cache-Control": "no-cache"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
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


def safe_repo_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json", name):
        raise RuntimeError(f"invalid published repo config filename: {name}")
    return name


def _preserve_tier(site_dir: Path, subscription: str, repo_dir: str,
                   report_json: str, report_md: str, expected_tier: str | None,
                   label: str) -> bool:
    """Preserve one published tier. Return False when that tier has no prior publication."""
    # Metadata first: three requests in parallel instead of three serialized
    # 20-second timeouts. Any fetch exception still aborts the deployment.
    with ThreadPoolExecutor(max_workers=3) as pool:
        sub_bytes, report_bytes, report_md_bytes = list(
            pool.map(fetch, (subscription, report_json, report_md)))
    values = (sub_bytes, report_bytes, report_md_bytes)
    if all(value is None for value in values):
        print(f"No previous {label} publication found; nothing to preserve")
        return False
    if any(value is None for value in values):
        raise RuntimeError(
            f"existing {label} publication is incomplete; refusing to deploy a site that could erase it"
        )

    try:
        published = json.loads(sub_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError(f"published {label} subscription is invalid JSON") from exc
    urls = published.get("urls")
    if not isinstance(urls, list):
        raise RuntimeError(f"published {label} subscription has no urls list")

    try:
        report = json.loads(report_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError(f"published {label} report is invalid JSON") from exc
    if expected_tier is not None and report.get("tier") != expected_tier:
        raise RuntimeError(f"published {label} report has an unexpected tier")
    expected = report.get("summary", {}).get("aggregate", {}).get("published_repos")
    if expected != len(urls) or not isinstance(expected, int) or isinstance(expected, bool):
        raise RuntimeError(f"published {label} report repo count does not match the subscription")

    # Validate every filename before issuing any request, then fetch all repo
    # configs concurrently. A strict tier has one repo, the wide tier has ~15;
    # serial fetches made the worst case 20s x N on top of every deploy.
    names: list[str] = []
    for entry in urls:
        if not isinstance(entry, dict) or not isinstance(entry.get("url"), str):
            raise RuntimeError(f"published {label} subscription has an invalid entry")
        names.append(safe_repo_name(entry["url"].rsplit("/", 1)[-1]))
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        bodies = list(pool.map(lambda name: fetch(repo_dir + "/" + name), names))

    repo_files: dict[str, bytes] = {}
    for name, body in zip(names, bodies):
        if body is None:
            raise RuntimeError(f"published {label} repo config {name} is missing")
        try:
            config = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise RuntimeError(f"published {label} repo config {name} is invalid JSON") from exc
        if not isinstance(config.get("sites"), list) or not config["sites"]:
            raise RuntimeError(f"published {label} repo config {name} is empty or invalid")
        repo_files[name] = body

    targets = {subscription: sub_bytes, report_json: report_bytes, report_md: report_md_bytes}
    for name, body in targets.items():
        path = site_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    for name, body in repo_files.items():
        path = site_dir / repo_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    print(f"Preserved prior {label} subscription ({len(urls)} repos)")
    return True


def preserve(site_dir: Path) -> bool:
    """Preserve both tiers. A tier absent from Pages is skipped, not an error."""
    preserved_any = False
    for subscription, repo_dir, report_json, report_md, expected_tier in TIERS:
        label = "my-vod-multi wide" if expected_tier == "wide" else "my-vod-multi strict"
        if _preserve_tier(site_dir, subscription, repo_dir, report_json,
                          report_md, expected_tier, label):
            preserved_any = True
    return preserved_any


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        preserve(args.site_dir)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, urllib.error.URLError) as exc:
        print(f"Could not preserve existing my-vod-multi files: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
