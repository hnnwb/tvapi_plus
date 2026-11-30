#!/usr/bin/env python3
"""Assemble the GitHub Pages site and prove no deploy can erase published state.

Every workflow that deploys Pages must call this script twice:

    python scripts/assemble_site.py --site-dir _site      # static content + indexes
    ... workflow-specific dynamic artifacts (VOD tiers / live playlists) ...
    python scripts/assemble_site.py --site-dir _site --verify

The second call refuses to continue when any required published file is
missing, empty, malformed, or internally inconsistent. That is what prevents a
full-site replacement from silently dropping the two custom VOD tiers or the
verified live playlists -- a failure mode that copy-pasted ``cp`` blocks in
four different workflows could not catch on their own.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STATIC_FILES = ("index.html", "styles.css", "app.js")
REPORT_FILES = (
    "upstream-changes.json",
    "verification-report.json",
    "interface-screening.json",
    "single-source-audit.json",
)
CATALOG_FILES = (
    "apps.json", "epg.json", "live.json", "magnet.json", "online.json",
    "search.json", "tools.json", "vod-multi.json", "vod-single.json",
)

# Files that must exist on every published site. Dynamic artifacts are produced
# or preserved by the calling workflow, but their presence is mandatory here.
REQUIRED_FILES = (
    *STATIC_FILES,
    "configs.json",
    "probe-status.json",
    "subscriptions/tvbox-multi.json",
    "subscriptions/tvbox-custom-single.json",
    "subscriptions/my-vod-multi.json",
    "subscriptions/my-vod-multi-wide.json",
    "reports/my-vod-multi-report.json",
    "reports/my-vod-multi-report.md",
    "reports/my-vod-multi-wide-report.json",
    "reports/my-vod-multi-wide-report.md",
    "daily-live.m3u", "daily-live.txt", "daily-live-status.json",
    "my-live.m3u", "my-live.txt", "my-live-status.json",
    *(f"catalog/{name}" for name in CATALOG_FILES),
    *(f"reports/{name}" for name in REPORT_FILES),
)

# (subscription path, repo directory, report path, expected tier)
TIERS = (
    ("subscriptions/my-vod-multi.json", "subscriptions/my-vod-multi-repos",
     "reports/my-vod-multi-report.json", "strict"),
    ("subscriptions/my-vod-multi-wide.json", "subscriptions/my-vod-multi-wide-repos",
     "reports/my-vod-multi-wide-report.json", "wide"),
)

LIVE_PREFIXES = ("daily-live", "my-live")


def build_probe_status(report_path: Path) -> dict:
    """Derive the small front-end probe index from the full report.

    The UI only reads id/status/stale/checked_at/last_success_at. Shipping the
    full per-endpoint evidence to every visitor wastes ~2/3 of the payload.
    """
    if not report_path.exists():
        return {"schema_version": 1, "generated_at": None, "probes": []}
    report = json.loads(report_path.read_text(encoding="utf-8"))
    probes = report.get("probes")
    if not isinstance(probes, list):
        raise ValueError("probe report has no probes list")
    slim = [
        {key: row.get(key) for key in ("id", "status", "stale", "checked_at", "last_success_at")}
        for row in probes if isinstance(row, dict)
    ]
    return {
        "schema_version": 1,
        "generated_at": report.get("generated_at"),
        "probes": slim,
    }


def assemble(site_dir: Path) -> None:
    site_dir.mkdir(parents=True, exist_ok=True)
    for name in STATIC_FILES:
        shutil.copy2(ROOT / name, site_dir / name)
    shutil.copytree(ROOT / "catalog", site_dir / "catalog", dirs_exist_ok=True)

    reports_dir = site_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    for name in REPORT_FILES:
        source = ROOT / "reports" / name
        if source.exists():
            shutil.copy2(source, reports_dir / name)

    full_probe = ROOT / "probe-report.json"
    if full_probe.exists():
        shutil.copy2(full_probe, site_dir / "probe-report.json")
    (site_dir / "probe-status.json").write_text(
        json.dumps(build_probe_status(full_probe), ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_subscriptions.py"),
         "--output-dir", str(site_dir)],
        cwd=ROOT, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("build_subscriptions.py failed while assembling the site")


def _load_json(path: Path, label: str) -> dict:
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"required published file is missing or empty: {label}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"required published file is not valid JSON: {label}") from exc


def _check_tier(site_dir: Path, subscription: str, repo_dir: str,
                report_path: str, expected_tier: str) -> None:
    sub = _load_json(site_dir / subscription, subscription)
    urls = sub.get("urls")
    if not isinstance(urls, list) or not urls:
        raise RuntimeError(f"{subscription} has no repository entries")
    report = _load_json(site_dir / report_path, report_path)
    if report.get("tier") != expected_tier:
        raise RuntimeError(f"{report_path} tier is {report.get('tier')!r}, expected {expected_tier!r}")
    expected = report.get("summary", {}).get("aggregate", {}).get("published_repos")
    if not isinstance(expected, int) or isinstance(expected, bool) or expected != len(urls):
        raise RuntimeError(f"{report_path} repo count {expected!r} does not match {subscription} ({len(urls)})")
    for entry in urls:
        if not isinstance(entry, dict) or not isinstance(entry.get("url"), str):
            raise RuntimeError(f"{subscription} contains an invalid entry")
        name = entry["url"].rsplit("/", 1)[-1]
        if not name.endswith(".json") or "/" in name or ".." in name:
            raise RuntimeError(f"{subscription} references an invalid repo filename: {name}")
        config = _load_json(site_dir / repo_dir / name, f"{repo_dir}/{name}")
        sites = config.get("sites")
        if not isinstance(sites, list) or not sites:
            raise RuntimeError(f"{repo_dir}/{name} has no sites")


def _check_live(site_dir: Path, prefix: str) -> None:
    status = _load_json(site_dir / f"{prefix}-status.json", f"{prefix}-status.json")
    hashes = status.get("playlist_sha256")
    if not isinstance(hashes, dict):
        raise RuntimeError(f"{prefix}-status.json has no playlist checksums")
    for name in (f"{prefix}.m3u", f"{prefix}.txt"):
        path = site_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"required published file is missing or empty: {name}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        expected = hashes.get(name)
        if not isinstance(expected, str) or digest != expected:
            raise RuntimeError(f"{name} bytes do not match {prefix}-status.json checksum")


def verify(site_dir: Path) -> None:
    """Fail fast unless the assembled site contains every required artifact."""
    missing = [name for name in REQUIRED_FILES
               if not (site_dir / name).is_file() or (site_dir / name).stat().st_size == 0]
    if missing:
        raise RuntimeError("incomplete Pages site; refusing to deploy. Missing: " + ", ".join(missing))
    for entry in REQUIRED_FILES:
        if entry.endswith(".json"):
            _load_json(site_dir / entry, entry)
    for args in TIERS:
        _check_tier(site_dir, *args)
    for prefix in LIVE_PREFIXES:
        _check_live(site_dir, prefix)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, required=True)
    parser.add_argument("--verify", action="store_true",
                        help="Only validate the already-assembled site")
    args = parser.parse_args()
    try:
        if args.verify:
            verify(args.site_dir)
            print(f"Pages site verified: {len(REQUIRED_FILES)} required files, "
                  f"{len(TIERS)} VOD tiers, {len(LIVE_PREFIXES)} live playlists")
        else:
            assemble(args.site_dir)
            print(f"Assembled static Pages site at {args.site_dir}")
    except (OSError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print(f"Site assembly/verification failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
