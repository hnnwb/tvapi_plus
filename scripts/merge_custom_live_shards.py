#!/usr/bin/env python3
"""Validate complete frozen scan shards and create successful-only M3U/TXT inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live  # noqa: E402
import prepare_custom_live_scan as preparation  # noqa: E402


def _fingerprint(url: str) -> str:
    return hashlib.sha256(live._normalized_channel_url(url).encode("utf-8")).hexdigest()


def merge(snapshot_path: Path, shard_root: Path, output_dir: Path, expected_shards: int) -> dict:
    snapshot_bytes = snapshot_path.read_bytes()
    snapshot_hash = hashlib.sha256(snapshot_bytes).hexdigest()
    snapshot = json.loads(snapshot_bytes.decode("utf-8"))
    preparation.validate_snapshot(snapshot)
    if snapshot.get("shard_count") != expected_shards:
        raise ValueError("scan snapshot schema or shard count mismatch")
    candidates = snapshot.get("channels")
    candidate_count = snapshot.get("candidate_count")
    if not isinstance(candidates, list) or not isinstance(candidate_count, int) or len(candidates) != candidate_count:
        raise ValueError("scan snapshot candidate count is invalid")
    by_fingerprint: dict[str, dict] = {}
    expected_by_shard = {index: set() for index in range(expected_shards)}
    for row in candidates:
        fp = row.get("fingerprint")
        shard = row.get("shard_index")
        if not isinstance(fp, str) or fp in by_fingerprint or not isinstance(shard, int) or shard not in expected_by_shard:
            raise ValueError("scan snapshot contains duplicate/malformed fingerprints or shard assignments")
        if _fingerprint(row["url"]) != fp:
            raise ValueError("scan snapshot URL fingerprint mismatch")
        by_fingerprint[fp] = row
        expected_by_shard[shard].add(fp)

    outcomes: dict[str, dict] = {}
    seen_shards: set[int] = set()
    for index in range(expected_shards):
        path = shard_root / f"shard-{index}.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("schema_version") != 1 or report.get("scan_id") != snapshot.get("scan_id"):
            raise ValueError(f"shard {index} does not belong to this frozen scan")
        if report.get("snapshot_sha256") != snapshot_hash or report.get("shard_count") != expected_shards:
            raise ValueError(f"shard {index} snapshot hash/count mismatch")
        if report.get("shard_index") != index or index in seen_shards:
            raise ValueError("missing, duplicate, or misnamed shard report")
        seen_shards.add(index)
        expected_set = expected_by_shard[index]
        if report.get("assigned_count") != len(expected_set):
            raise ValueError(f"shard {index} assigned count mismatch")
        results = report.get("results")
        if not isinstance(results, list) or len(results) != len(expected_set):
            raise ValueError(f"shard {index} result count mismatch")
        shard_seen: set[str] = set()
        for result in results:
            fp = result.get("fingerprint")
            if fp not in expected_set or fp in shard_seen or fp in outcomes:
                raise ValueError(f"shard {index} has an unexpected or duplicate result")
            if result.get("status") not in {"sample-decoded", "failed"}:
                raise ValueError(f"shard {index} contains a nonterminal probe status")
            shard_seen.add(fp)
            outcomes[fp] = result
        if shard_seen != expected_set:
            raise ValueError(f"shard {index} omits frozen candidates")
    if seen_shards != set(range(expected_shards)) or set(outcomes) != set(by_fingerprint):
        raise ValueError("full scan coverage does not exactly match the frozen candidate manifest")

    rows = []
    for fp, candidate in by_fingerprint.items():
        outcome = outcomes[fp]
        row = live.Channel(
            name=candidate["name"], url=candidate["url"], source_id=candidate["source_id"],
            source_name=candidate["source_name"], source_url=candidate["source_url"],
            catalog_status=candidate["catalog_status"], group_hint=candidate.get("group_hint", ""),
            tvg_id=candidate.get("tvg_id", ""), logo=candidate.get("logo", ""),
            country=candidate.get("country", ""), group=candidate["group"],
            status=outcome["status"], status_detail=outcome.get("detail", ""),
            alternatives=candidate.get("alternatives", []), source_feed_url=candidate["source_feed_url"],
        )
        rows.append((fp, row))
    rows.sort(key=lambda item: (live.GROUP_ORDER.index(item[1].group) if item[1].group in live.GROUP_ORDER else len(live.GROUP_ORDER), item[1].name.casefold(), item[0]))
    all_rows = [row for _, row in rows]
    decoded = [row for row in all_rows if row.status == "sample-decoded"]
    failed_count = len(all_rows) - len(decoded)
    generated_at = snapshot["generated_at"]
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "custom-live-sample-decoded.m3u").write_text(live.m3u_text(decoded, generated_at), encoding="utf-8")
    (output_dir / "custom-live-sample-decoded.txt").write_text(live.txt_text(decoded), encoding="utf-8")
    merged_report = {
        "schema_version": 1,
        "generated_at": generated_at,
        "scan_id": snapshot["scan_id"],
        "source_manifest_sha256": snapshot_hash,
        "selection_policy": snapshot["selection_policy"],
        "excluded_sources": snapshot["excluded_sources"],
        "limits": {"shard_count": expected_shards, "candidate_count": candidate_count,
                    "selected_source_count": snapshot["selected_source_count"],
                    "shard_candidate_counts": snapshot["shard_candidate_counts"]},
        "summary": {"unique_channels": candidate_count, "selected_for_probe": candidate_count,
                    "sample_decoded": len(decoded), "failed": failed_count, "not_tested": 0,
                    "sample_decoded_playlist_channels": len(decoded), "playlist_channels_written": candidate_count,
                    "shard_count": expected_shards, "shards_complete": expected_shards,
                    "probe_method": "all frozen unique candidates assigned to hostname-exclusive shards; bounded public HTTP media sample decoded locally with FFmpeg; not client playback"},
        "source_summary": snapshot["source_summary"],
        "selected_source_ids": snapshot["selected_source_ids"],
        "sources": snapshot["sources"],
        "channels": [live.row_document(row) for row in all_rows],
    }
    report_dir = output_dir / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / "custom-live-status.json").write_text(json.dumps(merged_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return merged_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--shard-root", type=Path, required=True)
    parser.add_argument("--shard-count", type=int, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = merge(args.snapshot, args.shard_root, args.output_dir, args.shard_count)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f"Shard merge failed: {exc}", file=sys.stderr)
        return 1
    summary = report["summary"]
    print(f"Merged complete scan: {summary['unique_channels']} candidates; {summary['sample_decoded']} decoded, {summary['failed']} failed, {summary['not_tested']} untested")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
