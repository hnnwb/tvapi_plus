#!/usr/bin/env python3
"""Refresh the personal curated live playlist from the day's verified pool.

The fixed channel set lives in config/my-live-channels.json. For each channel we
prefer an address that the daily full scan sample-decoded today; when the daily
pool has no match we fall back to curated seed addresses that decode today; when
neither works we keep the seed address but mark it ``seed-only`` so no channel
silently disappears and nothing is misreported as verified.

This script never claims client playback or licensing. ``sample-decoded`` means a
bounded public media sample decoded in this run only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live  # noqa: E402

SCHEMA_VERSION = 1
DEFAULT_MANIFEST = ROOT / "config" / "my-live-channels.json"
BAD_URL = re.compile(r"(?i)(authinfo|access[_-]?token|token=|signature=)")

# Traditional -> simplified mappings used by the upstream collector. Kept local
# so the refresh has no dependency on throwaway scripts.
_T2S = {
    "電": "电", "視": "视", "體": "体", "節": "节", "錄": "录", "臺": "台", "灣": "湾",
    "國": "国", "際": "际", "華": "华", "語": "语", "頻": "频", "聞": "闻", "綜": "综",
    "藝": "艺", "兒": "儿", "農": "农", "業": "业", "財": "财", "戲": "戏", "劇": "剧",
    "奧": "奥", "與": "与", "會": "会", "資": "资", "訊": "讯", "場": "场", "賽": "赛",
    "類": "类", "衛": "卫", "東": "东", "寧": "宁", "陝": "陕", "肅": "肃", "遼": "辽",
    "龍": "龙", "蘇": "苏", "貴": "贵", "雲": "云", "數": "数", "無": "无", "綫": "线",
    "線": "线", "歐": "欧", "軍": "军", "導": "导", "環": "环", "亞": "亚", "獨": "独",
    "規": "规", "畫": "画", "動": "动", "雙": "双", "發": "发", "現": "现", "證": "证",
    "認": "认", "識": "识", "優": "优", "質": "质", "飛": "飞", "書": "书", "講": "讲",
    "試": "试", "驗": "验", "廣": "广", "滬": "沪", "錫": "锡", "揚": "扬", "鹽": "盐",
    "豐": "丰", "飲": "饮", "選": "选", "學": "学", "術": "术", "醫": "医", "報": "报",
}
_LANG = [
    ("ru", "俄语"), ("fr", "法语"), ("sp", "西班牙语"), ("ar", "阿拉伯语"),
    ("en", "英语"), ("doc", "纪录片"), ("documentary", "纪录片"),
    ("f", "法语"), ("alby", "阿尔巴尼亚语"),
]


def match_key(name: str) -> str:
    """Normalize a channel name to a match key shared with the daily pool."""
    value = unicodedata.normalize("NFKC", name)
    value = "".join(_T2S.get(char, char) for char in value).lower()
    value = re.sub(r"[\s\-_·|，,（）()【】\[\]『』「」.。!！?？]", "", value)
    value = re.sub(r"(超高清|高清|标清|4k|8k|uhd|fhd|hd|sd)$", "", value)
    cctv = re.match(r"^cctv(\d+)(plus|\+|k)?", value)
    if cctv:
        return "id:cctv" + cctv.group(1) + ("plus" if cctv.group(2) in ("plus", "+") else "")
    for code, label in _LANG:
        if value.startswith("cgtn" + code):
            return "cgtn" + label
    return value


def url_fingerprint(url: str) -> str:
    return hashlib.sha256(live._normalized_channel_url(url).encode("utf-8")).hexdigest()


def load_manifest(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported manifest schema")
    channels = payload.get("channels")
    if not isinstance(channels, list) or not channels:
        raise ValueError("manifest has no channels")
    seen: set[str] = set()
    result: list[dict] = []
    for row in channels:
        name, group, seeds = row.get("name"), row.get("group"), row.get("seed_urls")
        if not isinstance(name, str) or not name.strip() or not isinstance(group, str) or not group:
            raise ValueError("manifest channel missing name/group")
        if not isinstance(seeds, list) or not all(isinstance(u, str) and u for u in seeds):
            raise ValueError(f"manifest channel {name} has invalid seed_urls")
        if name in seen:
            raise ValueError(f"duplicate manifest channel {name}")
        seen.add(name)
        clean_seeds: list[str] = []
        for url in seeds:
            allowed, _ = live.channel_url_allowed(url)
            # A comma in the URL would be misparsed as a TXT field separator.
            if allowed and "," not in url and not BAD_URL.search(url) and url not in clean_seeds:
                clean_seeds.append(url)
        result.append({"name": name.strip(), "group": group, "seed_urls": clean_seeds})
    return result


def load_pool(m3u_path: Path, txt_path: Path, local_path: Path | None) -> tuple[dict[str, list[str]], set[str]]:
    """Return match-key -> verified URLs and the set of verified URL fingerprints."""
    by_key: dict[str, list[str]] = defaultdict(list)
    fingerprints: set[str] = set()
    rows, _ = live.parse_m3u(m3u_path.read_text(encoding="utf-8"))
    for row in rows:
        url = row["url"].strip()
        allowed, _ = live.channel_url_allowed(url)
        if not allowed or "," in url or BAD_URL.search(url):
            continue
        key = match_key(row["name"])
        if url not in by_key[key]:
            by_key[key].append(url)
        fingerprints.add(url_fingerprint(url))
    txt_rows, _ = live.parse_txt(txt_path.read_text(encoding="utf-8"))
    for row in txt_rows:
        url = row["url"].strip()
        allowed, _ = live.channel_url_allowed(url)
        if not allowed or "," in url or BAD_URL.search(url):
            continue
        key = match_key(row["name"])
        if url not in by_key[key]:
            by_key[key].append(url)
        fingerprints.add(url_fingerprint(url))
    if local_path and local_path.exists():
        payload = json.loads(local_path.read_text(encoding="utf-8"))
        for entry in payload.get("entries", []):
            url = entry.get("url", "")
            allowed, _ = live.channel_url_allowed(url)
            if not allowed or "," in url or BAD_URL.search(url):
                continue
            key = match_key(entry.get("name", ""))
            if url not in by_key[key]:
                by_key[key].append(url)
            fingerprints.add(url_fingerprint(url))
    return by_key, fingerprints


def probe(url: str) -> bool:
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-rw_timeout", "8000000",
        "-i", url, "-t", "2", "-f", "null", "-",
    ]
    try:
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def refresh(channels: list[dict], pool: dict[str, list[str]], fingerprints: set[str],
            probe_seeds: bool, workers: int) -> list[dict]:
    """Pick usable addresses for each channel and record their evidence level."""
    # De-duplicate candidate seed probes across channels while keeping order.
    seeds: list[str] = []
    for row in channels:
        for url in row["seed_urls"]:
            if url not in seeds:
                seeds.append(url)
    seed_ok: dict[str, bool] = {}
    if probe_seeds:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(probe, url): url for url in seeds}
            for future in as_completed(futures):
                seed_ok[futures[future]] = future.result()

    output: list[dict] = []
    used_primary: set[str] = set()  # normalized endpoints already used as a primary
    for row in channels:
        key = match_key(row["name"])
        urls: list[str] = []
        seen: set[str] = set()
        for url in pool.get(key, []):
            if url not in seen:
                seen.add(url)
                urls.append(url)
        if urls:
            level, source = "daily-verified", "当日全量验证池"
        else:
            ranked = []
            for url in row["seed_urls"]:
                if url_fingerprint(url) in fingerprints:
                    ranked.append((0, url))  # seed already decoded today under another name
                elif seed_ok.get(url):
                    ranked.append((1, url))  # seed decoded today by direct probe
                else:
                    ranked.append((2, url))  # kept but not verified today
            ranked.sort(key=lambda item: item[0])
            urls = [url for _, url in ranked]
            level = "seed-reverified" if ranked and ranked[0][0] in (0, 1) else "seed-only"
            source = "精选种子地址"

        # Regional variants (e.g. CCTV4 欧洲/美洲) share a normalized name and can
        # resolve to the same first endpoint. Give each channel a distinct primary
        # so the published playlists contain no duplicate endpoints.
        free = [url for url in urls if live._normalized_channel_url(url) not in used_primary]
        primary = free[0] if free else ""
        if primary:
            used_primary.add(live._normalized_channel_url(primary))
        backups = [url for url in urls if url != primary
                   and live._normalized_channel_url(url) not in used_primary][:2]

        # Never emit a channel row without a valid primary URL: it would break
        # the M3U/TXT pairing and fail publication validation. Channels whose
        # only addresses carry credentials or are already used are dropped.
        if not primary:
            level = "no-usable-url"
            source = "无可用地址（种子地址含凭据被过滤或端点重复，且当日验证池无独立地址）"
        output.append({
            "name": row["name"], "group": row["group"],
            "url": primary, "backups": backups,
            "level": level, "source": source,
        })
    return output


def write_outputs(rows: list[dict], output_dir: Path, scan_id: str, probe_seeds: bool) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    published_rows = [row for row in rows if row["url"]]
    dropped = [row["name"] for row in rows if not row["url"]]
    channels: list[live.Channel] = []
    for row in published_rows:
        channels.append(live.Channel(
            name=row["name"], url=row["url"], source_id="my-live",
            source_name=row["source"], source_url="", catalog_status="ok",
            group=row["group"], status="sample-decoded" if row["level"] != "seed-only" else "unverified",
        ))
    generated_at = datetime.now(timezone.utc).isoformat()
    m3u_bytes = live.m3u_text(channels, generated_at).encode("utf-8")
    # TXT needs backups appended; build it here (txt_text writes only the primary).
    text_lines: list[str] = []
    # Preserve the manifest's group order, but keep known core groups first.
    all_groups: list[str] = []
    for row in rows:
        if row["group"] not in all_groups:
            all_groups.append(row["group"])
    ordered_groups = [g for g in live.GROUP_ORDER if g in all_groups]
    ordered_groups += [g for g in all_groups if g not in ordered_groups]
    for group in ordered_groups:
        items = [r for r in rows if r["group"] == group]
        if not items:
            continue
        items = [item for item in items if item["url"]]
        if not items:
            continue
        text_lines.append(f"{group},#genre#")
        for item in items:
            name = item["name"].replace(",", " ")
            line = f"{name},{item['url']}"
            for backup in item["backups"]:
                line += "," + backup
            text_lines.append(line)
    txt_bytes = ("\n".join(text_lines) + "\n").encode("utf-8")
    (output_dir / "my-live.m3u").write_bytes(m3u_bytes)
    (output_dir / "my-live.txt").write_bytes(txt_bytes)
    level_counts = Counter(row["level"] for row in rows)
    group_counts = Counter(row["group"] for row in published_rows)
    status = {
        "schema_version": SCHEMA_VERSION,
        "scan_id": scan_id,
        "generated_at": generated_at,
        "target_channel_count": len(rows),
        "channel_count": len(published_rows),
        "no_usable_url_count": len(dropped),
        "no_usable_url_channels": dropped,
        "group_counts": dict(group_counts),
        "verification_level_counts": dict(level_counts),
        "daily_verified_count": level_counts.get("daily-verified", 0),
        "seed_reverified_count": level_counts.get("seed-reverified", 0),
        "seed_only_count": level_counts.get("seed-only", 0),
        "seed_probe_enabled": probe_seeds,
        "playlist_sha256": {
            "my-live.m3u": hashlib.sha256(m3u_bytes).hexdigest(),
            "my-live.txt": hashlib.sha256(txt_bytes).hexdigest(),
        },
        "channels": published_rows,
        "note": (
            "daily-verified addresses decoded as bounded media samples in the same-day full scan; "
            "seed-reverified addresses decoded today; seed-only addresses were NOT verified today and "
            "are kept for channel coverage; no-usable-url channels are excluded from the playlists "
            "and listed above. None of these establish client playback or licensing."
        ),
    }
    (output_dir / "my-live-status.json").write_text(
        json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--verified-m3u", type=Path, required=True,
                        help="sample-decoded M3U from the day's merge step (raw URLs)")
    parser.add_argument("--verified-txt", type=Path, required=True,
                        help="sample-decoded TXT from the day's merge step (raw URLs)")
    parser.add_argument("--local-verified", type=Path, default=ROOT / "data" / "custom-live-local-verified.json")
    parser.add_argument("--daily-status", type=Path, required=True,
                        help="daily custom-live-status.json, used for scan_id traceability")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--scan-id", type=str, default="", help="override scan id (else read from --daily-status)")
    parser.add_argument("--no-probe-seeds", action="store_true",
                        help="skip FFmpeg re-verification of seed addresses (faster, less evidence)")
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    try:
        channels = load_manifest(args.manifest)
        pool, fingerprints = load_pool(args.verified_m3u, args.verified_txt, args.local_verified)
        daily = json.loads(args.daily_status.read_text(encoding="utf-8"))
        scan_id = args.scan_id or daily.get("scan_id", "")
        if not scan_id:
            raise ValueError("daily status has no scan_id")
        rows = refresh(channels, pool, fingerprints, not args.no_probe_seeds, args.workers)
        status = write_outputs(rows, args.output_dir, scan_id, not args.no_probe_seeds)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f"my-live refresh failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Refreshed my-live: {status['channel_count']} channels "
        f"(daily-verified={status['daily_verified_count']}, "
        f"seed-reverified={status['seed_reverified_count']}, "
        f"seed-only={status['seed_only_count']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
