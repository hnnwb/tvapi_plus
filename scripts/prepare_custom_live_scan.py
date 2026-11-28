#!/usr/bin/env python3
"""Fetch selected catalog feeds once and freeze a deterministic full-scan manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live  # noqa: E402


def _canonical_bytes(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _fingerprint(url: str) -> str:
    return hashlib.sha256(live._normalized_channel_url(url).encode("utf-8")).hexdigest()


def validate_snapshot(snapshot: dict) -> dict:
    if not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1:
        raise ValueError("unsupported scan snapshot schema")
    count = snapshot.get("candidate_count")
    shard_count = snapshot.get("shard_count")
    channels = snapshot.get("channels")
    shard_loads = snapshot.get("shard_candidate_counts")
    if (not isinstance(count, int) or count < 1 or count > live.MAX_PROBES_PER_RUN
            or not isinstance(channels, list) or len(channels) != count):
        raise ValueError("snapshot candidate count is inconsistent or exceeds the full-scan safety limit")
    if not isinstance(shard_count, int) or not 1 <= shard_count <= 64:
        raise ValueError("snapshot shard count is invalid")
    if not isinstance(shard_loads, list) or len(shard_loads) != shard_count:
        raise ValueError("snapshot shard candidate counts are invalid")
    if not isinstance(snapshot.get("generated_at"), str) or not isinstance(snapshot.get("selection_policy"), dict):
        raise ValueError("snapshot is missing generation time or selection policy")
    source_count = snapshot.get("selected_source_count")
    sources = snapshot.get("sources")
    if not isinstance(source_count, int) or not isinstance(sources, list) or len(sources) != source_count or not sources:
        raise ValueError("snapshot source manifest is inconsistent")
    source_ids = [row.get("id") if isinstance(row, dict) else None for row in sources]
    if any(not isinstance(source_id, str) or not source_id for source_id in source_ids):
        raise ValueError("snapshot source IDs are missing or invalid")
    if len(set(source_ids)) != source_count:
        raise ValueError("snapshot source IDs are duplicated")
    selected_ids = snapshot.get("selected_source_ids")
    if selected_ids != source_ids:
        raise ValueError("snapshot selected source IDs do not match the frozen source manifest")
    observed_source_summary: dict[str, int] = defaultdict(int)
    for row in sources:
        if not isinstance(row, dict):
            raise ValueError("snapshot contains a malformed selected feed report")
        status = row.get("fetch_status")
        if status not in {"ok", "failed"}:
            raise ValueError("snapshot selected feed report is not terminal")
        if not isinstance(row.get("name"), str) or not row.get("name"):
            raise ValueError("snapshot selected feed report is missing its name")
        if not isinstance(row.get("catalog_source_reference"), str) or not isinstance(row.get("catalog_feed_reference"), str):
            raise ValueError("snapshot selected feed report is missing provenance")
        if status == "ok":
            if not isinstance(row.get("parsed"), int) or row["parsed"] < 1:
                raise ValueError("successful source report has no parsed channel rows")
        elif not isinstance(row.get("error"), str) or not row["error"]:
            raise ValueError("failed source report has no diagnostic")
        observed_source_summary[status] += 1
    source_summary = snapshot.get("source_summary")
    if not isinstance(source_summary, dict) or source_summary != dict(observed_source_summary):
        raise ValueError("snapshot source summary does not match selected feed results")
    actual_loads = [0] * shard_count
    host_shards: dict[str, int] = {}
    seen: set[str] = set()
    successful_source_set = {row["id"] for row in sources if row["fetch_status"] == "ok"}
    required_fields = {"name", "url", "source_id", "source_name", "source_url", "source_feed_url", "catalog_status", "group", "alternatives"}
    for row in channels:
        if not isinstance(row, dict) or not required_fields.issubset(row):
            raise ValueError("snapshot contains a malformed candidate")
        if not all(isinstance(row.get(field), str) and row[field] for field in ("name", "url", "source_id", "source_name", "source_url", "source_feed_url", "group")):
            raise ValueError("snapshot candidate has missing provenance or display metadata")
        if row["source_id"] not in successful_source_set:
            raise ValueError("snapshot candidate references a source whose feed was not collected successfully")
        if not isinstance(row.get("alternatives"), list) or not all(isinstance(item, dict) for item in row["alternatives"]):
            raise ValueError("snapshot candidate alternatives are malformed")
        fp = row.get("fingerprint")
        shard = row.get("shard_index")
        if not isinstance(fp, str) or not re.fullmatch(r"[0-9a-f]{64}", fp) or fp in seen:
            raise ValueError("snapshot contains a missing or duplicate endpoint fingerprint")
        if _fingerprint(row["url"]) != fp:
            raise ValueError("snapshot candidate fingerprint does not match endpoint")
        host = urllib.parse.urlsplit(row["url"]).hostname
        if not host or not isinstance(shard, int) or isinstance(shard, bool) or not 0 <= shard < shard_count:
            raise ValueError("snapshot candidate has invalid host/shard assignment")
        host = host.lower().rstrip(".")
        if host in host_shards and host_shards[host] != shard:
            raise ValueError("one hostname is assigned to multiple probe shards")
        host_shards[host] = shard
        actual_loads[shard] += 1
        seen.add(fp)
    if actual_loads != shard_loads:
        raise ValueError("snapshot shard loads do not match candidate assignments")
    claimed = snapshot.get("scan_id")
    digest_input = dict(snapshot)
    digest_input.pop("scan_id", None)
    if not isinstance(claimed, str) or hashlib.sha256(_canonical_bytes(digest_input)).hexdigest() != claimed:
        raise ValueError("snapshot scan ID does not match its frozen contents")
    return {"candidate_count": count, "shard_count": shard_count, "selected_source_count": source_count,
            "shard_candidate_counts": actual_loads}


def assign_hosts(rows: list[live.Channel], shard_count: int) -> tuple[dict[str, int], list[int]]:
    """Assign each hostname to exactly one shard while greedily balancing candidate counts."""
    if shard_count < 1:
        raise ValueError("shard_count must be positive")
    host_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        host = (urllib.parse.urlsplit(row.url).hostname or "").lower().rstrip(".")
        if not host:
            raise ValueError("candidate URL has no hostname")
        host_counts[host] += 1
    loads = [0] * shard_count
    assignments: dict[str, int] = {}
    # Greedy largest-host-first bin packing keeps every hostname in one shard while limiting
    # the slowest single host's impact on one six-hour GitHub Actions job.
    for host, count in sorted(host_counts.items(), key=lambda item: (-item[1], item[0])):
        shard = min(range(shard_count), key=lambda index: (loads[index], index))
        assignments[host] = shard
        loads[shard] += count
    return assignments, loads


def prepare(config_path: Path, catalog_dir: Path, output: Path, shard_count: int, workers: int) -> dict:
    if not 1 <= shard_count <= 64:
        raise ValueError("shard_count must be in 1..64")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    validated = live.validate_config(config, catalog_dir)
    candidates, source_report = live.collect_candidates(config, catalog_dir, workers=workers)
    expected_sources = validated["selected_sources"]
    source_rows = source_report.get("sources", [])
    if len(source_rows) != expected_sources:
        raise ValueError(
            f"source collection returned {len(source_rows)} reports for {expected_sources} selected feeds; "
            "refusing a snapshot with unaccounted-for sources"
        )
    source_successes = sum(row.get("fetch_status") == "ok" for row in source_rows)
    if source_successes == 0:
        failed = [{"id": row.get("id", "?"),
                   "attempts": row.get("fetch_attempts", 0),
                   "error": row.get("error") or "source fetch did not complete"}
                  for row in source_rows if row.get("fetch_status") != "ok"]
        raise ValueError(f"no selected source feeds could be collected; failed={failed}")
    if not candidates:
        raise ValueError("successfully collected source feeds produced no safe channel candidates")
    deduped, dedupe_summary = live.deduplicate(candidates, config["source_ids"])
    if not deduped:
        raise ValueError("candidate deduplication produced an empty scan")
    host_shards, loads = assign_hosts(deduped, shard_count)
    host_counts: dict[str, int] = defaultdict(int)
    for row in deduped:
        host = (urllib.parse.urlsplit(row.url).hostname or "").lower().rstrip(".")
        host_counts[host] += 1
    max_host_count = max(host_counts.values(), default=0)
    max_shard_count = max(loads, default=0)
    per_channel = config["policy"]["channel_probe_budget_seconds"]
    # A fully occupied hostname is limited by its per-host gate; overall shard throughput is
    # limited by the worker pool. Allow ten minutes for runner/bootstrap and scheduling overhead.
    worst_case_probe_seconds = max(
        (max_host_count + live.MAX_CONCURRENT_PER_HOST - 1) // live.MAX_CONCURRENT_PER_HOST,
        (max_shard_count + workers - 1) // workers,
    ) * per_channel
    required_seconds = worst_case_probe_seconds + 10 * 60
    if required_seconds > config["policy"]["max_channel_probe_run_seconds"]:
        raise ValueError(
            f"largest host/shard workload needs about {required_seconds}s including overhead, "
            "exceeding the frozen shard budget"
        )

    channels = []
    seen = set()
    for row in deduped:
        fingerprint = hashlib.sha256(live._normalized_channel_url(row.url).encode("utf-8")).hexdigest()
        if fingerprint in seen:
            raise ValueError("deduplicated candidate snapshot contains repeated endpoint fingerprints")
        seen.add(fingerprint)
        host = (urllib.parse.urlsplit(row.url).hostname or "").lower().rstrip(".")
        channels.append({
            "fingerprint": fingerprint,
            "shard_index": host_shards[host],
            "name": row.name,
            "url": row.url,
            "source_id": row.source_id,
            "source_name": row.source_name,
            "source_url": row.source_url,
            "source_feed_url": row.source_feed_url,
            "catalog_status": row.catalog_status,
            "group_hint": row.group_hint,
            "tvg_id": row.tvg_id,
            "logo": row.logo,
            "country": row.country,
            "group": row.group,
            "alternatives": row.alternatives,
        })
    snapshot = {
        "schema_version": 1,
        "generated_at": live.dt.datetime.now(live.dt.timezone.utc).replace(microsecond=0).isoformat(),
        "shard_count": shard_count,
        "candidate_count": len(channels),
        "source_summary": source_report["summary"],
        "selected_source_count": expected_sources,
        "selected_source_ids": list(config["source_ids"]),
        "sources": source_rows,
        "selection_policy": config["policy"],
        "excluded_sources": [{"id": key, "rationale": value} for key, value in sorted(config["excluded_source_ids"].items())],
        "dedupe_summary": dedupe_summary,
        "shard_candidate_counts": loads,
        "channels": channels,
    }
    snapshot["scan_id"] = hashlib.sha256(_canonical_bytes(snapshot)).hexdigest()
    validate_snapshot(snapshot)
    output.mkdir(parents=True, exist_ok=True)
    path = output / "scan-input.json"
    data = json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    path.write_bytes(data)
    (output / "scan-input.sha256").write_text(hashlib.sha256(data).hexdigest() + "  scan-input.json\n", encoding="ascii")
    return {"scan_id": snapshot["scan_id"], "candidate_count": len(channels), "shard_count": shard_count,
            "shard_candidate_counts": loads, "source_count": expected_sources, "bytes": len(data)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=live.DEFAULT_CONFIG)
    parser.add_argument("--catalog", type=Path, default=live.DEFAULT_CATALOG)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--shards", type=int, default=16)
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args()
    try:
        result = prepare(args.config, args.catalog, args.output_dir, args.shards, args.workers)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f"Custom live scan preparation failed: {exc}", file=sys.stderr)
        return 1
    print("Prepared frozen custom-live scan: " + json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
