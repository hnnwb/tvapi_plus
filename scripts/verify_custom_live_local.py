#!/usr/bin/env python3
"""Verify mainland-focused live candidates from a mainland network and record the result.

The daily GitHub Actions runner is not on a mainland network, so many mainland
linear channels cannot be sampled there. This script performs exactly the same
bounded HTTP fetch plus forced-demuxer FFmpeg sample decode, but on the machine
that runs it, and writes a small, dated snapshot that the publisher merges into
the public playlist. Nothing is published without a decoded sample.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import re
import sys
import urllib.parse
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live  # noqa: E402

DEFAULT_SNAPSHOT = ROOT / "data" / "custom-live-local-verified.json"
DEFAULT_GROUPS = ("央视", "卫视", "地方频道", "特色频道", "港澳台")
SCHEMA_VERSION = 1
MAX_URLS_PER_CHANNEL = 4


def fingerprint(url: str) -> str:
    return hashlib.sha256(live._normalized_channel_url(url).encode("utf-8")).hexdigest()


def host_of(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")


def probe_rows(items: list[tuple[str, str]], workers: int, per_host: int,
               budget_seconds: float, per_channel_seconds: float) -> dict[str, tuple[str, str]]:
    """Probe every (channel key, url) target once, bounding per-host concurrency and wall clock."""
    queues: dict[str, deque[tuple[str, str]]] = defaultdict(deque)
    for key, url in items:
        queues[host_of(url)].append((key, url))
    results: dict[str, tuple[str, str]] = {}
    deadline = live.time.monotonic() + budget_seconds
    inflight_per_host: dict[str, int] = defaultdict(int)
    ring = deque(sorted(queues))
    in_ring = set(ring)
    futures: dict[concurrent.futures.Future, tuple[str, str]] = {}
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)

    def run(target: tuple[str, str]) -> tuple[str, str]:
        channel_deadline = min(deadline, live.time.monotonic() + per_channel_seconds)
        return live.probe_channel(target[1], deadline=channel_deadline)

    def schedule() -> None:
        while len(futures) < workers and ring and live.time.monotonic() < deadline:
            scheduled = False
            for _ in range(len(ring)):
                host = ring.popleft()
                in_ring.discard(host)
                if not queues[host]:
                    continue
                if inflight_per_host[host] >= per_host:
                    ring.append(host)
                    in_ring.add(host)
                    continue
                target = queues[host].popleft()
                inflight_per_host[host] += 1
                futures[pool.submit(run, target)] = target
                if queues[host]:
                    ring.append(host)
                    in_ring.add(host)
                scheduled = True
                break
            if not scheduled:
                return

    try:
        schedule()
        while futures and live.time.monotonic() < deadline:
            done, _ = concurrent.futures.wait(
                futures, timeout=max(0.0, deadline - live.time.monotonic()),
                return_when=concurrent.futures.FIRST_COMPLETED,
            )
            if not done:
                break
            for future in done:
                target = futures.pop(future)
                host = host_of(target[1])
                try:
                    results[fingerprint(target[1])] = future.result()
                except Exception as exc:  # noqa: BLE001 - recorded, not raised
                    results[fingerprint(target[1])] = ("failed", live._safe_exception(exc))
                inflight_per_host[host] -= 1
                if queues[host] and inflight_per_host[host] < per_host and host not in in_ring:
                    ring.append(host)
                    in_ring.add(host)
            schedule()
    finally:
        for future in futures:
            future.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
    return results


def verify(config_path: Path, catalog_dir: Path, snapshot_path: Path, groups: tuple[str, ...],
           workers: int, per_host: int, budget_seconds: float, per_channel_seconds: float,
           source_workers: int = 8, extra_source_ids: tuple[str, ...] = ()) -> dict:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if extra_source_ids:
        # Verify extra catalog feeds locally without adding them to the daily scan.
        excluded = config.setdefault("excluded_source_ids", {})
        for source_id in extra_source_ids:
            if source_id in excluded:
                excluded.pop(source_id)
            if source_id not in config["source_ids"]:
                config["source_ids"].append(source_id)
    live.validate_config(config, catalog_dir)
    raw, source_status = live.collect_candidates(config, catalog_dir, workers=source_workers)
    channels, dedupe_stats = live.deduplicate(raw, config["source_ids"])
    targets = [row for row in channels if row.group in groups]
    # A channel may carry several equivalent stream URLs after deduplication. Probe
    # the primary and a few alternatives, then publish the first URL that decodes,
    # otherwise one dead primary would hide working alternatives for that channel.
    per_channel_urls: dict[int, list[str]] = {}
    items: list[tuple[str, str]] = []
    # Deduplicate on the normalized fingerprint, because the publisher rejects two
    # entries whose URLs normalize to the same endpoint (e.g. an explicit :80).
    seen_urls: set[str] = set()
    for index, row in enumerate(targets):
        candidates = [row.url]
        for alt in getattr(row, "alternatives", []) or []:
            alt_url = alt.get("url") if isinstance(alt, dict) else getattr(alt, "url", None)
            if alt_url:
                candidates.append(str(alt_url))
        picked: list[str] = []
        for url in candidates:
            allowed, _ = live.channel_url_allowed(url)
            url_key = fingerprint(url)
            if not allowed or url_key in seen_urls:
                continue
            seen_urls.add(url_key)
            picked.append(url)
            if len(picked) >= MAX_URLS_PER_CHANNEL:
                break
        per_channel_urls[index] = picked
        items.extend((str(index), url) for url in picked)
    results = probe_rows(items, workers, per_host, budget_seconds, per_channel_seconds)
    entries = []
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for index, row in enumerate(targets):
        status, detail, decoded_url = "not-tested", "wall-clock budget exhausted before this row was probed", ""
        for url in per_channel_urls[index]:
            url_status, url_detail = results.get(fingerprint(url), ("not-tested", detail))
            if url_status == "sample-decoded":
                status, detail, decoded_url = url_status, url_detail, url
                break
            if url_status != "not-tested":
                status, detail = url_status, url_detail
        counts[row.group]["tested"] += 1
        counts[row.group][status] += 1
        if status != "sample-decoded":
            continue
        entries.append({
            "name": row.name,
            "group": row.group,
            "url": decoded_url,
            "tvg_id": row.tvg_id,
            "url_fingerprint": fingerprint(decoded_url),
            "channel_status": status,
            "channel_status_detail": detail,
            "catalog_source_id": row.source_id,
        })
    entries.sort(key=lambda item: (live.GROUP_ORDER.index(item["group"]), item["name"], item["url"]))
    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "verified_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "network": "mainland network (China Telecom Qingdao AS4134 CHINANET)",
        "method": ("bounded public HTTP fetch; HLS playlist/variant/latest segment and optional init map; "
                   "forced-demuxer FFmpeg decode from pipe-only bytes; not client playback"),
        "groups": list(groups),
        "candidate_rows": len(targets),
        "probed_urls": len(items),
        "max_urls_per_channel": MAX_URLS_PER_CHANNEL,
        "sample_decoded": len(entries),
        "group_counts": {group: sum(1 for item in entries if item["group"] == group) for group in live.GROUP_ORDER},
        "probe_counts": {group: dict(values) for group, values in counts.items()},
        "source_summary": source_status["summary"],
        "dedupe": dedupe_stats,
        "entries": entries,
    }
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=live.DEFAULT_CONFIG)
    parser.add_argument("--catalog", type=Path, default=live.DEFAULT_CATALOG)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT)
    parser.add_argument("--groups", default=",".join(DEFAULT_GROUPS))
    parser.add_argument("--workers", type=int, default=24)
    parser.add_argument("--per-host", type=int, default=4)
    parser.add_argument("--budget-seconds", type=float, default=5400)
    parser.add_argument("--per-channel-seconds", type=float, default=30)
    parser.add_argument("--extra-source-ids", default="",
                        help="Comma-separated catalog source ids verified only in this local snapshot")
    args = parser.parse_args()
    groups = tuple(group.strip() for group in args.groups.split(",") if group.strip())
    unknown = [group for group in groups if group not in live.GROUP_ORDER]
    if unknown:
        parser.error("unknown channel groups: " + ", ".join(unknown))
    try:
        extra_sources = tuple(item.strip() for item in args.extra_source_ids.split(",") if item.strip())
        snapshot = verify(args.config, args.catalog, args.snapshot, groups, args.workers,
                          args.per_host, args.budget_seconds, args.per_channel_seconds,
                          extra_source_ids=extra_sources)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"Local verification failed: {exc}", file=sys.stderr)
        return 1
    print(f"Local verification wrote {args.snapshot}: "
          f"{snapshot['sample_decoded']}/{snapshot['candidate_rows']} rows decoded")
    for group in live.GROUP_ORDER:
        if group in snapshot["group_counts"]:
            print(f"  {group}: {snapshot['group_counts'][group]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
