#!/usr/bin/env python3
"""Publish only unique channels whose bounded local media sample decoded."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live  # noqa: E402
from build_custom_live import _normalized_channel_url  # noqa: E402


def fingerprint(url: str) -> str:
    return hashlib.sha256(_normalized_channel_url(url).encode("utf-8")).hexdigest()


def m3u_urls(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    urls: list[str] = []
    for index, line in enumerate(lines):
        if line.startswith("#EXTINF:"):
            if index + 1 >= len(lines) or not lines[index + 1].strip() or lines[index + 1].startswith("#"):
                raise ValueError("M3U entry is missing its URL")
            urls.append(lines[index + 1].strip())
    return urls


def txt_urls(path: Path) -> list[str]:
    urls: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.rstrip().endswith(",#genre#"):
            continue
        if "," not in line:
            raise ValueError("TXT channel row is missing its URL separator")
        urls.append(line.split(",", 1)[1].strip())
    return urls


def _group_counts_from_m3u(path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#EXTINF:"):
            continue
        match = re.search(r'\bgroup-title="([^"]+)"', line)
        if not match:
            raise ValueError("sample-decoded playlist row has no group title")
        group = match.group(1)
        counts[group] = counts.get(group, 0) + 1
    return counts


LOCAL_SNAPSHOT_SCHEMA = 1


def load_local_verified(path: Path | None) -> tuple[list[dict], dict | None]:
    """Load an optional dated snapshot verified on a mainland network."""
    if path is None or not path.exists():
        return [], None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != LOCAL_SNAPSHOT_SCHEMA:
        raise ValueError("local verification snapshot has an unsupported schema")
    entries = payload.get("entries")
    if not isinstance(entries, list):
        raise ValueError("local verification snapshot has no entries")
    verified_at = payload.get("verified_at")
    if not isinstance(verified_at, str) or not verified_at:
        raise ValueError("local verification snapshot has no verification timestamp")
    checked: list[dict] = []
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError("local verification snapshot entry is not an object")
        url, group, name = row.get("url"), row.get("group"), row.get("name")
        if not isinstance(url, str) or not isinstance(group, str) or not isinstance(name, str) or not name.strip():
            raise ValueError("local verification snapshot entry is incomplete")
        if row.get("channel_status") != "sample-decoded":
            raise ValueError("local verification snapshot contains a non-decoded entry")
        allowed, reason = live.channel_url_allowed(url)
        if not allowed:
            raise ValueError(f"local verification snapshot entry fails URL checks: {reason}")
        if group not in live.GROUP_ORDER:
            raise ValueError(f"local verification snapshot entry has an unknown group: {group}")
        if row.get("url_fingerprint") != fingerprint(url):
            raise ValueError("local verification snapshot entry fingerprint does not match its URL")
        checked.append(row)
    fingerprints = [row["url_fingerprint"] for row in checked]
    if len(set(fingerprints)) != len(fingerprints):
        raise ValueError("local verification snapshot contains duplicate endpoints")
    return checked, payload


def merge_local_verified(primary: list[live.Channel], local_rows: list[dict]) -> tuple[list[live.Channel], int]:
    """Add dated mainland-verified channels that the current scan could not decode."""
    seen = {fingerprint(row.url) for row in primary}
    merged = list(primary)
    added = 0
    for row in local_rows:
        if row["url_fingerprint"] in seen:
            continue
        seen.add(row["url_fingerprint"])
        merged.append(live.Channel(
            name=row["name"], url=row["url"], source_id=str(row.get("catalog_source_id", "local-verified")),
            source_name="本地大陆网络已验证", source_url="", catalog_status="ok",
            tvg_id=row.get("tvg_id", ""), group=row["group"], status="sample-decoded",
            status_detail=row.get("channel_status_detail", "")))
        added += 1
    order = {group: index for index, group in enumerate(live.GROUP_ORDER)}
    merged.sort(key=lambda item: (order.get(item.group, len(order)), item.name, item.url))
    return merged, added


def publish(input_dir: Path, site_dir: Path, local_snapshot: Path | None = None,
            prefix: str = "custom-live") -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", prefix):
        raise ValueError("public playlist prefix contains unsupported characters")
    report_path = input_dir / "reports" / "custom-live-status.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    summary = report.get("summary")
    channels = report.get("channels")
    if not isinstance(summary, dict) or not isinstance(channels, list):
        raise ValueError("custom-live report has no summary/channels")
    if report.get("schema_version") != 1 or not isinstance(report.get("scan_id"), str):
        raise ValueError("custom-live report has no validated frozen scan identity")

    unique_candidates = summary.get("unique_channels")
    selected = summary.get("selected_for_probe")
    untested = summary.get("not_tested")
    if not isinstance(unique_candidates, int) or unique_candidates < 1:
        raise ValueError("report has no unique candidate channels")
    if selected != unique_candidates or untested != 0:
        raise ValueError(f"refusing partial scan: unique={unique_candidates}, probed={selected}, not_tested={untested}")

    source_rows = report.get("sources")
    expected_sources = report.get("limits", {}).get("selected_source_count")
    selected_source_ids = report.get("selected_source_ids")
    source_summary = report.get("source_summary")
    if (not isinstance(source_rows, list) or not isinstance(expected_sources, int)
            or isinstance(expected_sources, bool) or len(source_rows) != expected_sources or not source_rows
            or not isinstance(selected_source_ids, list) or len(selected_source_ids) != expected_sources
            or len(set(selected_source_ids)) != expected_sources
            or any(not isinstance(row, dict) or row.get("fetch_status") not in {"ok", "failed"}
                   or not isinstance(row.get("id"), str) or not row.get("id") for row in source_rows)):
        raise ValueError("refusing publication because selected source fetch results are not fully accounted for")
    source_ids = [row["id"] for row in source_rows]
    if len(set(source_ids)) != expected_sources or source_ids != selected_source_ids:
        raise ValueError("refusing publication because source rows do not match the selected source manifest")
    observed_source_summary: dict[str, int] = {}
    for row in source_rows:
        observed_source_summary[row["fetch_status"]] = observed_source_summary.get(row["fetch_status"], 0) + 1
        if row["fetch_status"] == "ok" and (not isinstance(row.get("parsed"), int) or row["parsed"] < 1):
            raise ValueError("refusing publication because a successful feed has no parsed rows")
        if row["fetch_status"] == "failed" and (not isinstance(row.get("error"), str) or not row["error"]):
            raise ValueError("refusing publication because a failed feed has no diagnostic")
    if not isinstance(source_summary, dict) or source_summary != observed_source_summary:
        raise ValueError("refusing publication because source summary does not match selected feed results")
    source_failures = [
        {"id": row["id"], "name": row.get("name", ""),
         "attempts": row.get("fetch_attempts", 0), "error": row["error"]}
        for row in source_rows if row["fetch_status"] == "failed"
    ]
    if summary.get("shards_complete") != summary.get("shard_count") or not isinstance(summary.get("shard_count"), int):
        raise ValueError("refusing publication because probe shard coverage is incomplete")

    successes = [row for row in channels if row.get("channel_status") == "sample-decoded"]
    success_rows = successes
    terminal_rows = [row for row in channels if row.get("channel_status") in {"sample-decoded", "failed"}]
    if len(terminal_rows) != unique_candidates:
        raise ValueError("refusing publication because channel report does not cover every candidate")
    expected = summary.get("sample_decoded_playlist_channels")
    if not isinstance(expected, int) or expected < 1 or len(successes) != expected:
        raise ValueError("refusing to publish an empty or inconsistent successful-only list")
    if summary.get("sample_decoded") != expected:
        raise ValueError("sample-decoded summary counters disagree")
    success_fingerprints = {row.get("url_fingerprint") for row in successes}
    if None in success_fingerprints or len(success_fingerprints) != expected:
        raise ValueError("successful report rows lack unique endpoint fingerprints")

    m3u_source = input_dir / "custom-live-sample-decoded.m3u"
    txt_source = input_dir / "custom-live-sample-decoded.txt"
    m3u_values = m3u_urls(m3u_source)
    txt_values = txt_urls(txt_source)
    m3u_fingerprints = [fingerprint(url) for url in m3u_values]
    txt_fingerprints = [fingerprint(url) for url in txt_values]
    if len(m3u_values) != expected or len(txt_values) != expected:
        raise ValueError("sample-decoded M3U/TXT row counts disagree with report")
    if len(set(m3u_fingerprints)) != expected or len(set(txt_fingerprints)) != expected:
        raise ValueError("refusing to publish duplicate stream URLs")
    if set(m3u_fingerprints) != success_fingerprints or set(txt_fingerprints) != success_fingerprints:
        raise ValueError("playlist endpoints do not exactly match the sample-decoded report rows")
    if set(m3u_fingerprints) != set(txt_fingerprints):
        raise ValueError("sample-decoded M3U and TXT contain different channel URLs")

    local_rows, local_meta = load_local_verified(local_snapshot)
    site_dir.mkdir(parents=True, exist_ok=True)
    if local_rows:
        parsed_rows: list[live.Channel] = []
        for row in success_rows:
            parsed_rows.append(live.Channel(
                name=row.get("name", ""), url=row["url"], source_id=str(row.get("catalog_source_id", "")),
                source_name=str(row.get("catalog_source_name", "")), source_url="", catalog_status="ok",
                tvg_id=row.get("tvg_id", ""), group=row.get("group", "其他频道"), status="sample-decoded",
                status_detail=row.get("channel_status_detail", "")))
        merged_rows, local_added = merge_local_verified(parsed_rows, local_rows)
        generated_at = str(report.get("generated_at", ""))
        m3u_bytes = live.m3u_text(merged_rows, generated_at).encode("utf-8")
        txt_bytes = live.txt_text(merged_rows).encode("utf-8")
        group_counts: dict[str, int] = {}
        for row in merged_rows:
            group_counts[row.group] = group_counts.get(row.group, 0) + 1
        published_count = len(merged_rows)
    else:
        local_added = 0
        group_counts = _group_counts_from_m3u(m3u_source)
        m3u_bytes = m3u_source.read_bytes()
        txt_bytes = txt_source.read_bytes()
        published_count = expected
    m3u_name = f"{prefix}.m3u"
    txt_name = f"{prefix}.txt"
    status_name = f"{prefix}-status.json"
    (site_dir / m3u_name).write_bytes(m3u_bytes)
    (site_dir / txt_name).write_bytes(txt_bytes)
    status = {
        "schema_version": 1,
        "classification_version": live.CLASSIFICATION_VERSION,
        "group_counts": group_counts,
        "scan_id": report.get("scan_id"),
        "generated_at": report.get("generated_at"),
        "candidate_channel_count": unique_candidates,
        "probed_channel_count": selected,
        "published_channel_count": published_count,
        "ci_sample_decoded_count": expected,
        "local_verified_count": local_added,
        "local_verified_at": (local_meta or {}).get("verified_at"),
        "local_verified_network": (local_meta or {}).get("network"),
        "sampled_success_count": summary.get("sample_decoded"),
        "sampled_failure_count": summary.get("failed"),
        "not_tested_count": untested,
        "selected_source_count": expected_sources,
        "successful_source_count": observed_source_summary.get("ok", 0),
        "failed_source_count": observed_source_summary.get("failed", 0),
        "source_failures": source_failures,
        "source_coverage_note": (
            "All candidates collected from successfully fetched and parsed selected feeds were scanned. "
            "Failed source feeds are listed above and are not counted as scanned candidates."
        ),
        "playlist_prefix": prefix,
        "playlist_sha256": {
            m3u_name: hashlib.sha256(m3u_bytes).hexdigest(),
            txt_name: hashlib.sha256(txt_bytes).hexdigest(),
        },
        "probe_method": summary.get("probe_method"),
        "note": "Only unique channels whose bounded media sample decoded locally are listed. This does not establish sustained availability or client playback compatibility.",
    }
    (site_dir / status_name).write_text(
        json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--site-dir", type=Path, required=True)
    parser.add_argument("--local-verified", type=Path, default=ROOT / "data" / "custom-live-local-verified.json",
                        help="optional dated snapshot verified on a mainland network")
    parser.add_argument("--prefix", default="custom-live",
                        help="public filename prefix for the playlists and status JSON")
    args = parser.parse_args()
    try:
        status = publish(args.input_dir, args.site_dir, args.local_verified, prefix=args.prefix)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(f"Published {status['published_channel_count']} unique sample-decoded channels")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
