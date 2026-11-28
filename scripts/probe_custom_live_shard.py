#!/usr/bin/env python3
"""Probe exactly one hostname-balanced partition of a frozen custom-live candidate snapshot."""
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


def run(snapshot_path: Path, output_dir: Path, shard_index: int, workers: int) -> dict:
    raw = snapshot_path.read_bytes()
    snapshot_hash = hashlib.sha256(raw).hexdigest()
    snapshot = json.loads(raw.decode("utf-8"))
    preparation.validate_snapshot(snapshot)
    channels = snapshot["channels"]
    shard_count = snapshot["shard_count"]
    if not 0 <= shard_index < shard_count:
        raise ValueError("invalid shard index")
    expected = []
    seen = set()
    for item in channels:
        fp = item.get("fingerprint")
        if not isinstance(fp, str) or fp in seen:
            raise ValueError("snapshot has missing or duplicate candidate fingerprint")
        seen.add(fp)
        if item.get("shard_index") == shard_index:
            if hashlib.sha256(live._normalized_channel_url(item["url"]).encode("utf-8")).hexdigest() != fp:
                raise ValueError("snapshot candidate fingerprint does not match endpoint")
            expected.append(live.Channel(
                name=item["name"], url=item["url"], source_id=item["source_id"],
                source_name=item["source_name"], source_url=item["source_url"],
                catalog_status=item["catalog_status"], group_hint=item.get("group_hint", ""),
                tvg_id=item.get("tvg_id", ""), logo=item.get("logo", ""), country=item.get("country", ""),
                group=item["group"], alternatives=item.get("alternatives", []), source_feed_url=item["source_feed_url"],
            ))
    if expected:
        summary = live.probe_channels(
            expected, max_probes=len(expected), workers=workers,
            budget_seconds=snapshot["selection_policy"]["max_channel_probe_run_seconds"],
            per_channel_budget_seconds=snapshot["selection_policy"]["channel_probe_budget_seconds"],
            probe_timeout=snapshot["selection_policy"]["channel_probe_timeout_seconds"],
            max_probe_bytes=snapshot["selection_policy"]["max_channel_probe_bytes"],
        )
        if summary["selected_for_probe"] != len(expected) or summary["not_tested"] != 0:
            raise ValueError(f"shard did not fully test its frozen assignment: {summary}")
    else:
        summary = {"selected_for_probe": 0, "sample_decoded": 0, "failed": 0, "not_tested": 0}
    rows = []
    for row in expected:
        rows.append({"fingerprint": hashlib.sha256(live._normalized_channel_url(row.url).encode("utf-8")).hexdigest(),
                     "status": row.status, "detail": row.status_detail})
    rows.sort(key=lambda row: row["fingerprint"])
    report = {
        "schema_version": 1,
        "scan_id": snapshot["scan_id"],
        "snapshot_sha256": snapshot_hash,
        "shard_index": shard_index,
        "shard_count": shard_count,
        "assigned_count": len(expected),
        "sample_decoded": summary["sample_decoded"],
        "failed": summary["failed"],
        "not_tested": summary["not_tested"],
        "results": rows,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / f"shard-{shard_index}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"shard_index": shard_index, "assigned_count": len(expected), "sample_decoded": summary["sample_decoded"], "failed": summary["failed"], "report": str(out)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--shard-index", type=int, required=True)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    try:
        result = run(args.snapshot, args.output_dir, args.shard_index, args.workers)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f"Custom live shard failed: {exc}", file=sys.stderr)
        return 1
    print("Completed custom-live probe shard: " + json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
