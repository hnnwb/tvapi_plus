#!/usr/bin/env python3
"""Reclassify an already verified public custom-live playlist without re-probing URLs."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live  # noqa: E402
import preserve_custom_live  # noqa: E402
import publish_custom_live  # noqa: E402

CLASSIFICATION_VERSION = 2


def _extinf_comma(line: str) -> int:
    payload = line.partition(":")[2]
    quoted = False
    for index, char in enumerate(payload):
        if char == '"':
            quoted = not quoted
        elif char == "," and not quoted:
            return len(line) - len(payload) + index
    raise ValueError("M3U EXTINF line has no display-name separator")


def _replace_group(line: str, group: str) -> str:
    separator = _extinf_comma(line)
    escaped = html.escape(group, quote=True)
    prefix = line[:separator]
    if re.search(r"(?i)\bgroup-title\s*=\s*\"[^\"]*\"", prefix):
        prefix = re.sub(r"(?i)\bgroup-title\s*=\s*\"[^\"]*\"",
                        f'group-title="{escaped}"', prefix, count=1)
    else:
        prefix += f' group-title="{escaped}"'
    return prefix + line[separator:]


def reclassify(m3u_bytes: bytes, txt_bytes: bytes, status_bytes: bytes,
               local_snapshot: Path | None = None, prefix: str = "custom-live") -> tuple[bytes, bytes, dict]:
    original_status = preserve_custom_live.validate(m3u_bytes, txt_bytes, status_bytes, prefix=prefix)
    try:
        m3u_text = m3u_bytes.decode("utf-8")
        txt_text = txt_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("published playlists are not valid UTF-8") from exc

    m3u_lines = m3u_text.splitlines()
    txt_lines = txt_text.splitlines()
    first_entry = next((i for i, line in enumerate(m3u_lines) if line.startswith("#EXTINF:")), len(m3u_lines))
    header = [line for line in m3u_lines[:first_entry] if line.strip()]
    m3u_rows: list[tuple[str, list[str]]] = []
    m3u_groups: dict[str, str] = {}
    m3u_count = 0
    index = first_entry
    while index < len(m3u_lines):
        if not m3u_lines[index].startswith("#EXTINF:"):
            if m3u_lines[index].strip():
                raise ValueError("unexpected M3U content before a channel entry")
            index += 1
            continue
        start = index
        next_entry = next((j for j in range(index + 1, len(m3u_lines)) if m3u_lines[j].startswith("#EXTINF:")), len(m3u_lines))
        block = m3u_lines[start:next_entry]
        url_positions = [j for j, line in enumerate(block) if live.check_catalog.is_http_url(line.strip())]
        if len(url_positions) != 1:
            raise ValueError("M3U entry must contain exactly one HTTP(S) URL")
        name, attrs = live._extinf_fields(block[0])
        url_position = url_positions[0]
        url = block[url_position].strip()
        if not name:
            raise ValueError("M3U channel row has invalid metadata")
        group = live.classify(
            name, attrs.get("tvg-id", ""), attrs.get("tvg-country", ""), attrs.get("group-title", "")
        )
        key = live._normalized_channel_url(url)
        if key in m3u_groups:
            raise ValueError("published M3U contains duplicate normalized endpoints")
        m3u_groups[key] = group
        block[0] = _replace_group(block[0], group)
        m3u_rows.append((group, block))
        m3u_count += 1
        index = next_entry

    txt_rows: list[tuple[str, str, str]] = []
    for line in txt_lines:
        if not line.strip() or line.rstrip().lower().endswith(",#genre#"):
            continue
        if "," not in line:
            raise ValueError("TXT contains a malformed channel row")
        name, url = (part.strip() for part in line.split(",", 1))
        key = live._normalized_channel_url(url)
        group = m3u_groups.get(key)
        if group is None:
            raise ValueError("TXT contains an endpoint missing from the M3U")
        txt_rows.append((group, name, url))
    merged_rows = 0
    snapshot_meta: dict | None = None
    if local_snapshot is not None:
        # Fold the dated mainland-verified snapshot into the already published set:
        # both sets are bounded-sample decodes, and endpoints are never duplicated.
        snapshot_rows, snapshot_meta = publish_custom_live.load_local_verified(local_snapshot)
        for item in snapshot_rows:
            url = item["url"]
            key = live._normalized_channel_url(url)
            if key in m3u_groups:
                continue
            group = item["group"]
            m3u_groups[key] = group
            entry = live.Channel(item["name"], url, "", "", "local-verification snapshot", "ok",
                                 tvg_id=item.get("tvg_id", ""), group=group,
                                 status="sample-decoded", status_detail=item.get("channel_status_detail", ""))
            block = live.m3u_text([entry], "").splitlines()
            m3u_rows.append((group, block))
            txt_rows.append((group, item["name"], url))
            m3u_count += 1
            merged_rows += 1
        if merged_rows and m3u_count != len(txt_rows):
            raise ValueError("merged M3U and TXT channel counts differ")
    if m3u_count != original_status["published_channel_count"] + merged_rows or len(txt_rows) != m3u_count:
        raise ValueError("channel counts changed while reclassifying")

    output_txt = []
    counts: Counter[str] = Counter()
    for group, name, url in txt_rows:
        counts[group] += 1
    for group in live.GROUP_ORDER:
        group_rows = [(name, url) for row_group, name, url in txt_rows if row_group == group]
        if not group_rows:
            continue
        output_txt.append(f"{group},#genre#")
        output_txt.extend(f"{name},{url}" for name, url in group_rows)
    if not header:
        header = ["#EXTM3U"]
    output_m3u = header[:]
    for group in live.GROUP_ORDER:
        for row_group, block in m3u_rows:
            if row_group == group:
                output_m3u.extend(block)
    updated_m3u = ("\n".join(output_m3u) + "\n").encode("utf-8")
    updated_txt = ("\n".join(output_txt) + "\n").encode("utf-8")
    status = dict(original_status)
    status["published_channel_count"] = m3u_count
    if snapshot_meta is not None:
        status["ci_sample_decoded_count"] = original_status["published_channel_count"]
        status["local_verified_count"] = merged_rows
        status["local_verified_at"] = snapshot_meta["verified_at"]
        status["local_verified_network"] = snapshot_meta["network"]
        status["local_merged_at"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
    status["classification_version"] = CLASSIFICATION_VERSION
    status["classification_updated_at"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
    status["group_counts"] = {group: counts[group] for group in live.GROUP_ORDER if counts[group]}
    status["classification_note"] = (
        "Groups were recalculated from channel names and explicit metadata. Obvious VOD/movie/program titles remain in Other; "
        "this text-based grouping does not prove that an item is a linear TV channel. Existing bounded sample-decode results are unchanged."
    )
    m3u_name, txt_name, _ = preserve_custom_live.files_for(prefix)
    status["playlist_prefix"] = prefix
    status["playlist_sha256"] = {
        m3u_name: hashlib.sha256(updated_m3u).hexdigest(),
        txt_name: hashlib.sha256(updated_txt).hexdigest(),
    }
    status_bytes_out = (json.dumps(status, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    preserve_custom_live.validate(updated_m3u, updated_txt, status_bytes_out, prefix=prefix)
    return updated_m3u, updated_txt, status_bytes_out


def fetch_public_files(prefix: str = "custom-live") -> tuple[bytes, bytes, bytes]:
    values = [preserve_custom_live.fetch(name) for name in preserve_custom_live.files_for(prefix)]
    if any(value is None for value in values):
        raise RuntimeError(f"current public {prefix} publication is missing or incomplete")
    return values[0], values[1], values[2]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--with-local-snapshot", type=Path, default=None,
                        help="merge this dated mainland-verified snapshot into the publication")
    parser.add_argument("--prefix", default="daily-live",
                        help="public filename prefix to regroup")
    args = parser.parse_args()
    try:
        m3u, txt, status = reclassify(*fetch_public_files(args.prefix),
                                      local_snapshot=args.with_local_snapshot, prefix=args.prefix)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        m3u_name, txt_name, status_name = preserve_custom_live.files_for(args.prefix)
        (args.output_dir / m3u_name).write_bytes(m3u)
        (args.output_dir / txt_name).write_bytes(txt)
        (args.output_dir / status_name).write_bytes(status)
        published = json.loads(status.decode("utf-8"))["published_channel_count"]
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"Live regrouping failed: {exc}", file=sys.stderr)
        return 1
    print(f"Regrouped {published} previously sample-decoded channels; no channel URLs were re-probed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
