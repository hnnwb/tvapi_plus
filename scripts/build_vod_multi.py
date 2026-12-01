#!/usr/bin/env python3
"""Build a strict, self-verifying custom multi-repository TVBox subscription.

Pipeline: collect candidates from four upstream sources (all addresses, no manual
pre-filter) -> parse configs into type-1 CMS APIs -> probe control plane -> bounded
media sample decode -> grade -> aggregate -> publish a multi-repo subscription.

Only APIs graded `cms-sample-decoded` enter the subscription. Quantity policy v2.1:
all strict-pass repos are included (no hard cut to 20), repos whose mean control
response exceeds the slow threshold are dropped, and a loose cap guards extremes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import ipaddress
import json
import re
import shutil
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import audit_single_sources as audit
import build_custom_live as live
from site_config import PAGES_BASE as BASE_URL
UPSTREAMS = {
    "jiji262": "https://raw.githubusercontent.com/jiji262/awesome-tvbox/main/README.md",
    "laoma528": "https://raw.githubusercontent.com/laoma528/awesome-zhuiju-free/main/resources/resources.json",
    "lubin776": "https://lubin776.github.io/tvbox-api-backup/list.txt",
}
CATALOG_FILES = ("vod-single.json", "vod-multi.json")
REPO_DIR = "subscriptions/my-vod-multi-repos"
SUBSCRIPTION_NAME = "my-vod-multi.json"
# Wide tier: control-plane-passed but NOT media-decoded. Kept in a separate
# directory so its repo configs never overwrite the strict tier's configs.
WIDE_REPO_DIR = "subscriptions/my-vod-multi-wide-repos"
WIDE_SUBSCRIPTION_NAME = "my-vod-multi-wide.json"
WIDE_REPORT_JSON = "my-vod-multi-wide-report.json"
WIDE_REPORT_MD = "my-vod-multi-wide-report.md"
WIDE_LEVELS = ("cms-sample-decoded", "cms-only")
DEFAULT_REPOS_LIMIT = 50
DEFAULT_SLOW_MS = 3000
# Bounded "proof surface": try more films/lines per API without loosening the
# strict sample-decode verdict. Every extra request is capped.
SEARCH_EXTRA_WORDS = ("电影", "4K", "连续剧")
MAX_SEARCH_CALLS = 3
MAX_VOD_IDS = 4
MAX_DETAIL_CALLS = 5
MAX_DECODE_CANDIDATES = 6
# Wide tier only: type-3 sites are passed through untouched for clients that can
# load the config's own Spider jar. They are never fetched, executed or verified
# here, so they are capped to keep each repo config a reasonable size.
MAX_SPIDER_SITES = 400
GENERIC_URL = re.compile(r"https?://[^\s`\"'<>|\\)\]}]+")
PROXY_PREFIXES = (
    "https://gh-proxy.com/", "https://gh-proxy.org/", "https://ghproxy.net/",
    "https://ghfast.top/", "http://ghproxy.net/", "https://cdn.jsdelivr.net/gh/",
)


def clean_url(value: object) -> str | None:
    """Normalize a raw address into a safe config URL, or reject it."""
    if not isinstance(value, str):
        return None
    url = value.strip().strip("`\"',;")
    for prefix in PROXY_PREFIXES:
        if url.startswith(prefix):
            rest = url[len(prefix):]
            if prefix.endswith("cdn.jsdelivr.net/gh/"):
                parts = rest.split("@", 1)
                repo = parts[0]
                ref = parts[1].split("/", 1)[0] if len(parts) > 1 else "HEAD"
                tail = rest.split("/", 2)[2] if len(rest.split("/", 2)) > 2 else ""
                url = f"https://raw.githubusercontent.com/{repo}/{ref}/{tail}"
            else:
                url = rest if rest.startswith(("http://", "https://")) else "https://" + rest
            break
    if "," in url or any(ch.isspace() for ch in url):
        return None
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username or parsed.password:
        return None
    try:
        literal = ipaddress.ip_address(parsed.hostname.strip("[]"))
        if not literal.is_global:
            return None
    except ValueError:
        pass
    return url.rstrip("/")


def parse_jiji262(markdown: str) -> list[dict]:
    """Take every URL in the README; prefer the table names where available."""
    named = {row["url"]: row["name"] for row in audit.candidates(markdown)}
    rows: list[dict] = []
    seen: set[str] = set()
    for raw in GENERIC_URL.findall(markdown):
        url = clean_url(raw)
        if not url or url in seen:
            continue
        seen.add(url)
        rows.append({"url": url, "name": named.get(url) or (urllib.parse.urlsplit(url).hostname or "")})
    return rows


def parse_laoma528(payload: object) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    resources = payload.get("resources", []) if isinstance(payload, dict) else []
    for resource in resources if isinstance(resources, list) else []:
        if not isinstance(resource, dict):
            continue
        for key in ("url", "configUrl", "link"):
            url = clean_url(resource.get(key))
            if not url or url in seen:
                continue
            seen.add(url)
            rows.append({"url": url, "name": str(resource.get("name") or urllib.parse.urlsplit(url).hostname)[:100]})
            break
    return rows


def parse_lubin776(text: str) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) < 4:
            continue
        url = clean_url(cells[3])
        if not url or url in seen:
            continue
        seen.add(url)
        rows.append({"url": url, "name": cells[0][:100]})
    return rows


def parse_catalog(catalog_dir: Path) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for name in CATALOG_FILES:
        path = catalog_dir / name
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for entry in payload if isinstance(payload, list) else []:
            if not isinstance(entry, dict):
                continue
            url = clean_url(entry.get("url"))
            if not url or url in seen:
                continue
            seen.add(url)
            rows.append({"url": url, "name": str(entry.get("name") or urllib.parse.urlsplit(url).hostname)[:100]})
    return rows


def collect_candidates(catalog_dir: Path, texts: dict[str, object]) -> tuple[list[dict], dict]:
    """Merge all upstream URLs, dedupe by normalized address, keep every source."""
    groups = {
        "jiji262": parse_jiji262(str(texts.get("jiji262") or "")),
        "laoma528": parse_laoma528(texts.get("laoma528")),
        "lubin776": parse_lubin776(str(texts.get("lubin776") or "")),
        "catalog": parse_catalog(catalog_dir),
    }
    found: dict[str, dict] = {}
    for source, rows in groups.items():
        for row in rows:
            entry = found.setdefault(row["url"], {"url": row["url"], "name": row["name"], "sources": []})
            if source not in entry["sources"]:
                entry["sources"].append(source)
            if len(row["name"]) > len(entry["name"]):
                entry["name"] = row["name"]
    stats = {source: len(rows) for source, rows in groups.items()}
    stats["unique"] = len(found)
    return list(found.values()), stats


def fetch_upstreams(timeout: int = audit.TIMEOUT) -> tuple[dict[str, object], dict]:
    """Fetch the three remote upstreams; a failed source is reported, not fatal."""
    texts: dict[str, object] = {}
    errors: dict[str, str] = {}
    for source, url in UPSTREAMS.items():
        try:
            response = audit.get(url, audit.MAX_CONFIG)
            body = response["body"]
            if source == "laoma528":
                texts[source] = audit.json_doc(body)
            else:
                texts[source] = body.decode("utf-8-sig", errors="replace")
        except Exception as exc:
            errors[source] = f"{type(exc).__name__}: {str(exc)[:180]}"
    return texts, errors


def repo_key(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or "repo").split(".")[0]
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", host).strip("_").lower() or "repo"
    return f"{base[:24]}_{hashlib.sha1(url.encode()).hexdigest()[:10]}"


def resolve_spider(raw: object, config_url: str) -> str:
    """Return an absolute http(s) Spider jar address, or "" when unusable.

    TVBox writes jar references as "./spider.jar" or "./spider.jar;md5;<hash>".
    The suffix is a client-side integrity hint, so it is kept verbatim.
    """
    if not isinstance(raw, str) or not raw.strip():
        return ""
    base, sep, suffix = raw.strip().partition(";")
    if not base:
        return ""
    resolved = urllib.parse.urljoin(config_url, base)
    if not resolved.lower().startswith(("http://", "https://")):
        return ""
    return resolved + (sep + suffix if sep else "")


def passthrough_site(site: dict) -> dict | None:
    """Copy a type-3 site for the wide tier without touching its fields.

    Fields such as ext/jar/playerType are Spider-specific and are consumed by
    the client, so dropping them would break the site.
    """
    if not site.get("key") or not site.get("api"):
        return None
    return {**site, "type": 3}


def parse_config(candidate: dict, body: bytes) -> dict:
    """Classify a config and extract its type-1 CMS APIs (type-3 is never run)."""
    out = {"candidate": candidate, "level": "config-unreadable", "apis": [],
           "spider_excluded": 0, "spider": "", "spider_sites": [], "reason": ""}
    try:
        config = audit.json_doc(body)
        sites = config.get("sites") if isinstance(config, dict) else None
        if not isinstance(sites, list) or not sites:
            out["level"] = "config-only"
            out["reason"] = "config readable but has no non-empty sites array"
            return out
        spider = resolve_spider(config.get("spider"), candidate["url"])
        out["spider"] = spider
        seen: set[str] = set()
        spider_keys: set[str] = set()
        for site in sites:
            if not isinstance(site, dict):
                continue
            site_type = str(site.get("type"))
            if site_type == "3":
                out["spider_excluded"] += 1
                # Only pass these through when the config ships a loadable jar;
                # a type-3 site without its jar is dead weight in the client.
                copied = passthrough_site(site) if spider else None
                key = str(site.get("key") or "")
                if (copied is not None and key not in spider_keys
                        and len(out["spider_sites"]) < MAX_SPIDER_SITES):
                    spider_keys.add(key)
                    out["spider_sites"].append(copied)
                continue
            if site_type != "1":
                continue
            api = audit.site_api_key(site, candidate["url"])
            if not api or api in seen:
                continue
            seen.add(api)
            out["apis"].append({
                "api": api,
                "name": str(site.get("name") or api)[:100],
                "key": str(site.get("key") or "")[:80],
                "config_url": candidate["url"],
                "config_sources": candidate["sources"],
            })
        out["level"] = "cms-candidates" if out["apis"] else "config-only"
        out["reason"] = "" if out["apis"] else "no usable type-1 CMS API"
    except Exception as exc:
        out["reason"] = f"{type(exc).__name__}: {str(exc)[:180]}"
    return out


def load_configs(candidates: list[dict], workers: int = 8) -> tuple[list[dict], dict]:
    """Fetch every candidate config with bounded GET; record failures by reason."""
    results: list[dict] = []

    def one(candidate: dict) -> dict:
        url = candidate["url"]
        try:
            response = audit.get(url, audit.MAX_CONFIG)
        except Exception as exc:
            reason = str(exc)
            level = "rejected-url" if "public" in reason or "credential" in reason or "DNS" in reason else "fetch-failed"
            return {"candidate": candidate, "level": level, "apis": [], "spider_excluded": 0,
                    "spider": "", "spider_sites": [],
                    "reason": f"{type(exc).__name__}: {reason[:180]}"}
        parsed = parse_config(candidate, response["body"])
        parsed["http"] = response["status"]
        parsed["config_ms"] = response["ms"]
        return parsed

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, candidate) for candidate in candidates]
        for future in as_completed(futures):
            results.append(future.result())
    stats: dict[str, int] = {}
    for result in results:
        stats[result["level"]] = stats.get(result["level"], 0) + 1
    return results, stats


def _is_wrapper_url(url: str) -> bool:
    """Detect player/interstitial pages that embed the real URL in a query param."""
    parsed = urllib.parse.urlsplit(url)
    if not parsed.query:
        return False
    for _, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
        if value.lower().startswith(("http://", "https://")):
            return True
    return False


def collect_streams(api: str, listing: dict) -> tuple[list[str], dict]:
    """Gather a bounded pool of candidate direct play URLs.

    The first film name from the list result seeds the search; generic words are
    tried as fallbacks so a single dead first result cannot sink a healthy site.
    Every dimension is capped. Returns (unique streams, per-stage test summary).
    """
    streams: list[str] = []
    tests: dict[str, list[dict]] = {"search": [], "detail": []}
    seen_ids: set[str] = set()
    search_words: list[str] = []
    first_name = str((listing.get("items") or [{}])[0].get("vod_name") or "")[:60]
    if first_name:
        search_words.append(first_name)
    for word in SEARCH_EXTRA_WORDS:
        if word not in search_words:
            search_words.append(word)
    search_calls = 0
    detail_calls = 0
    for keyword in search_words:
        if search_calls >= MAX_SEARCH_CALLS or len(streams) >= MAX_DECODE_CANDIDATES:
            break
        search = audit.api_probe(api, {"ac": "list", "wd": keyword, "pg": 1})
        search_calls += 1
        tests["search"].append({k: search.get(k) for k in ("ok", "http", "ms", "nonempty", "rows")})
        if not search.get("ok") or not search.get("nonempty"):
            continue
        for item in (search.get("items") or [])[:MAX_VOD_IDS]:
            if detail_calls >= MAX_DETAIL_CALLS or len(streams) >= MAX_DECODE_CANDIDATES:
                break
            if not isinstance(item, dict):
                continue
            item_id = item.get("vod_id")
            if item_id is None or str(item_id) in seen_ids:
                continue
            seen_ids.add(str(item_id))
            detail = audit.api_probe(api, {"ac": "detail", "ids": str(item_id)})
            detail_calls += 1
            tests["detail"].append({k: detail.get(k) for k in ("ok", "http", "ms", "nonempty", "rows")})
            if not detail.get("ok") or not detail.get("nonempty"):
                continue
            for row in detail.get("items") or []:
                if isinstance(row, dict):
                    streams.extend(audit.playable_urls(row))
            # Prefer real media URLs over player-wrapper/interstitial pages so
            # the bounded decode budget is not spent on HTML shells.
            direct = [u for u in streams if not _is_wrapper_url(u)]
            streams = list(dict.fromkeys(direct or streams))[:MAX_DECODE_CANDIDATES]
    summary = {
        "search_calls": search_calls,
        "detail_calls": detail_calls,
        "search_ok": sum(bool(x.get("ok") and x.get("nonempty")) for x in tests["search"]),
        "detail_ok": sum(bool(x.get("ok") and x.get("nonempty")) for x in tests["detail"]),
        "stages": tests,
    }
    return streams[:MAX_DECODE_CANDIDATES], summary


def probe_api(api_row: dict) -> dict:
    """Control plane (list/search/detail) then bounded media sample decode."""
    out = {**api_row, "level": "cms-only", "reason": "", "control_ms": None,
           "sample_urls": [], "sample_detail": "", "tests": {}, "collect": {}}
    started = time.monotonic()
    try:
        audit.check_public_http(api_row["api"])
    except Exception as exc:
        out["level"] = "rejected-url"
        out["reason"] = f"{type(exc).__name__}: {str(exc)[:180]}"
        return out
    try:
        listing = audit.api_probe(api_row["api"], {"ac": "list", "pg": 1})
        out["tests"]["list"] = {k: listing.get(k) for k in ("ok", "http", "ms", "nonempty", "rows")}
        # Control latency is the first list response only: widening the proof
        # surface must not inflate latency and wrongly drop repos as "slow".
        out["control_ms"] = listing.get("ms") if isinstance(listing.get("ms"), int) else round((time.monotonic() - started) * 1000)
        if not listing.get("ok") or not listing.get("nonempty"):
            out["reason"] = "CMS list did not return a non-empty parseable result"
            return out
        streams, collect = collect_streams(api_row["api"], listing)
        out["collect"] = collect
        if not streams:
            out["reason"] = "no direct HTTP(S) play URL from bounded search/detail attempts"
            return out
    except Exception as exc:
        out["reason"] = f"{type(exc).__name__}: {str(exc)[:180]}"
        if out["control_ms"] is None:
            out["control_ms"] = round((time.monotonic() - started) * 1000)
        return out
    out["sample_urls"] = streams
    for stream in streams:
        try:
            status, detail_text = live.probe_channel(stream)
        except Exception as exc:
            status, detail_text = "failed", f"{type(exc).__name__}: {str(exc)[:180]}"
        if status == "sample-decoded":
            out["level"] = "cms-sample-decoded"
            out["reason"] = "CMS control plane passed and a bounded media sample decoded"
            out["sample_detail"] = detail_text
            out["decoded_url"] = stream
            return out
        entry = f"{status}: {detail_text}"
        out["sample_detail"] = entry if not out["sample_detail"] else out["sample_detail"] + " | " + entry
    out["reason"] = "CMS control plane passed but no bounded media sample decoded"
    return out


def probe_all(apis: list[dict], workers: int = 6) -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor, as_completed
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(probe_api, api) for api in apis]
        for future in as_completed(futures):
            results.append(future.result())
    results.sort(key=lambda row: (row.get("control_ms") or 10**9, row["api"]))
    return results


def aggregate_repos(probed: list[dict], slow_ms: int = DEFAULT_SLOW_MS,
                    limit: int = DEFAULT_REPOS_LIMIT,
                    accepted_levels: tuple[str, ...] = ("cms-sample-decoded",),
                    config_meta: dict[str, dict] | None = None,
                    include_spider: bool = False) -> tuple[list[dict], dict]:
    """Group accepted APIs by config; drop slow repos; cap only as a guard.

    accepted_levels defaults to the strict tier. The wide tier passes both
    cms-sample-decoded and cms-only (control plane passed, media not decoded).
    include_spider is wide-tier only: it appends the config's own type-3 sites
    verbatim and carries its Spider jar address. Those sites are never fetched
    or executed here, so they count as passthrough, not as verified sites.
    """
    accepted = [row for row in probed if row["level"] in accepted_levels]
    by_config: dict[str, list[dict]] = {}
    seen_apis: set[str] = set()
    duplicates = 0
    for row in sorted(accepted, key=lambda r: r.get("control_ms") or 10**9):
        api = row["api"]
        if api in seen_apis:
            duplicates += 1
            continue
        seen_apis.add(api)
        by_config.setdefault(row["config_url"], []).append(row)
    repos: list[dict] = []
    for config_url, rows in by_config.items():
        samples = [r.get("control_ms") for r in rows if isinstance(r.get("control_ms"), int)]
        mean_ms = round(sum(samples) / len(samples)) if samples else None
        slow = mean_ms is not None and mean_ms > slow_ms
        meta = (config_meta or {}).get(config_url, {})
        spider = str(meta.get("spider") or "")
        # type 1 is mandatory: it tells the client this is a JSON CMS API.
        # Omitting it makes TVBox/FongMi fall back to type 0 (XML) and the
        # site renders empty even though the API itself is healthy.
        verified = [{"name": r["name"], "api": r["api"], "key": r["key"], "type": 1}
                    for r in rows]
        passthrough = (list(meta.get("spider_sites") or [])
                       if include_spider and spider else [])
        repos.append({
            "key": repo_key(config_url),
            "name": rows[0]["name"],
            "config_url": config_url,
            "sources": rows[0]["config_sources"],
            "spider": spider if include_spider else "",
            "sites": verified + passthrough,
            "site_count": len(verified),
            "passthrough_count": len(passthrough),
            "mean_control_ms": mean_ms,
            "slow_dropped": slow,
        })
    kept = [r for r in repos if not r["slow_dropped"]]
    kept.sort(key=lambda r: (r["mean_control_ms"] if r["mean_control_ms"] is not None else 10**9, r["key"]))
    cap_hit = len(kept) > limit
    kept = kept[:limit]
    stats = {
        "accepted_levels": list(accepted_levels),
        "strict_pass_apis": len(accepted),
        "duplicate_apis_dropped": duplicates,
        "repos_before_slow_filter": len(repos),
        "slow_repos_dropped": len(repos) - len([r for r in repos if not r["slow_dropped"]]),
        "repos_before_cap": len(kept) + (len([r for r in repos if not r["slow_dropped"]]) - len(kept)),
        "cap_hit": cap_hit,
        "published_repos": len(kept),
        "published_sites": sum(r["site_count"] for r in kept),
        "passthrough_sites": sum(r["passthrough_count"] for r in kept),
        "slow_ms": slow_ms,
        "limit": limit,
    }
    return kept, stats


def build_subscription(repos: list[dict], base_url: str = BASE_URL,
                       repo_dir: str = REPO_DIR) -> dict:
    prefix = base_url.rstrip("/") + "/" + repo_dir + "/"
    return {"urls": [{"name": repo["name"], "url": prefix + repo["key"] + ".json"} for repo in repos]}


def build_report(generated_at: str, method: str, candidate_stats: dict, config_stats: dict,
                 level_stats: dict, aggregate_stats: dict, probed: list[dict], repos: list[dict],
                 upstream_errors: dict, tier: str = "strict") -> dict:
    is_wide = tier == "wide"
    return {
        "schema_version": 1,
        "tier": tier,
        "generated_at": generated_at,
        "method": method + (" WIDE TIER: control-plane-passed APIs (cms-only included) are published WITHOUT media decode proof."
                            if is_wide else ""),
        "verified": not is_wide,
        "playback_warning": (
            "UNVERIFIED: these entries passed CMS control plane but no media sample decoded. "
            "They may fail to play; for a playback-verified list use the strict my-vod-multi.json."
            if is_wide else
            "sample-decoded is bounded media evidence only, not client playback, persistence, or licensing."
        ),
        "grading": {
            "cms-sample-decoded": "control plane passed and bounded media sample decoded; enters both tiers",
            "cms-only": ("control plane passed but sample decode failed; enters WIDE tier only, unverified"
                         if is_wide else "control plane passed but sample decode failed; excluded"),
            "config-only": "config readable but no usable type-1 CMS; excluded",
            "config-unreadable": "config could not be parsed; excluded",
            "rejected-url": "URL rejected by public-address/credential policy; excluded",
            "fetch-failed": "config fetch failed; excluded",
            "spider-excluded": ("type-3 sites; never executed by this pipeline, passed through unverified in the wide tier"
                                if is_wide else "type-3 sites; never executed, excluded"),
        },
        "quantity_policy": "v2.1: accepted repos included in full; mean control response over slow threshold dropped; loose cap only as extreme guard",
        "summary": {
            "candidates": candidate_stats,
            "configs": config_stats,
            "api_levels": level_stats,
            "aggregate": aggregate_stats,
            "upstream_errors": upstream_errors,
        },
        "repos": repos,
        "apis": probed,
    }


def render_markdown(report: dict) -> str:
    summary = report["summary"]
    is_wide = report.get("tier") == "wide"
    title = "# 自定义多仓源宽松档报告（未验证可播）" if is_wide else "# 自定义多仓源分级报告（严格验证档）"
    if is_wide:
        criterion = (
            "**宽松档**：`cms-sample-decoded` 与 `cms-only`（CMS 控制面 list/搜索/详情全通，"
            "但媒体样本未解码成功）均进入订阅。**这些源未经真实解码验证，可能无法播放**，"
            "仅供自行挑选试用；需要能播的清单请用严格档 `my-vod-multi.json`。"
            "本档还会把每个配置自带的 type-3（Spider）站点连同其 jar 地址原样透传，"
            "供能加载 jar 的客户端使用；这些站点同样未验证，且本流程从不下载或执行 jar。"
        )
    else:
        criterion = (
            "只有 `cms-sample-decoded`（CMS 控制面全通 + 有界媒体样本解码成功）进入订阅；"
            "`cms-only` 及更弱等级一律不进。"
        )
    lines = [
        title,
        "",
        f"生成时间：{report['generated_at']}",
        "",
        "## 口径",
        "",
        criterion,
        "数量策略 v2.1：入选仓全量收录，"
        f"平均控制面响应超过 {summary['aggregate']['slow_ms']} 毫秒的仓剔除，"
        f"{summary['aggregate']['limit']} 仓为极端兜底上限。",
        "",
        "## 统计",
        "",
        f"- 候选 URL：{summary['candidates'].get('unique', 0)}（四源全纳入去重）",
        f"- 配置状态：{summary['configs']}",
        f"- API 分级：{summary['api_levels']}",
        f"- 入选仓数：{summary['aggregate'].get('published_repos', 0)}，"
        f"{'已验证站点' if is_wide else '站点数'}：{summary['aggregate'].get('published_sites', 0)}",
        *(["- 透传 Spider 站点："
           f"{summary['aggregate'].get('passthrough_sites', 0)}（未验证，需客户端自行加载 jar）"]
          if is_wide else []),
        f"- 上游抓取失败：{summary['upstream_errors'] or '无'}",
        "",
        "## 入选仓",
        "",
    ]
    if is_wide:
        lines += ["| 名称 | 验证站点 | 透传 Spider | 平均响应(ms) | 来源 |",
                  "|---|---:|---:|---:|---|"]
    else:
        lines += ["| 名称 | 站点数 | 平均响应(ms) | 来源 |", "|---|---:|---:|---|"]
    for repo in report["repos"]:
        if is_wide:
            lines.append(
                f"| {repo.get('name', '')} | {repo.get('site_count', 0)} | "
                f"{repo.get('passthrough_count', 0)} | {repo.get('mean_control_ms', '')} | "
                f"{', '.join(repo.get('sources', []))} |")
        else:
            lines.append(
                f"| {repo.get('name', '')} | {repo.get('site_count', 0)} | "
                f"{repo.get('mean_control_ms', '')} | {', '.join(repo.get('sources', []))} |")
    lines += [
        "",
        ("> 警告：宽松档未经媒体解码验证，条目可能无法播放；不代表客户端实播、持续可用或版权授权。"
         if is_wide else
         "> `sample-decoded` 仅代表该次有界样本解码成功，不等于客户端实播、持续可用或版权授权。"),
        "",
    ]
    return "\n".join(lines)


def compact_report(report: dict) -> dict:
    """Shrink the per-API evidence before publishing, without losing totals.

    ``sample_urls`` / ``sample_detail`` hold long third-party URLs and error
    strings. They dominate the report (~70% of bytes) but only the first couple
    of samples and the leading failure reason are useful for triage. Printed
    reports are written compactly; the in-memory report is left untouched.

    Per-repo ``sites`` arrays are dropped as well: the wide tier passes through
    hundreds of type-3 sites and the same lists are already published verbatim
    in the per-repo config files. Only the counts belong in the report.
    """
    slim = dict(report)
    slim["repos"] = [
        {k: v for k, v in repo.items() if k != "sites"}
        for repo in report.get("repos") or []
    ]
    rows = report.get("apis", [])
    slim["apis"] = []
    for row in rows:
        trimmed = {k: v for k, v in row.items() if k not in ("sample_urls", "sample_detail")}
        trimmed["sample_urls"] = list(row.get("sample_urls") or [])[:2]
        trimmed["sample_detail"] = str(row.get("sample_detail") or "")[:200]
        slim["apis"].append(trimmed)
    return slim


def write_outputs(output_dir: Path, subscription: dict, repos: list[dict], report: dict,
                  wide_bundle: dict | None = None) -> None:
    """Write the strict tier; also write the wide tier when a bundle is supplied.

    The two tiers use separate repo directories so identical repo keys never
    overwrite each other's config files.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "subscriptions").mkdir(parents=True, exist_ok=True)

    def emit_tier(repo_dir_name: str, sub_name: str, tier_repos: list[dict], tier_sub: dict) -> None:
        repo_dir = output_dir / repo_dir_name
        repo_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "subscriptions" / sub_name).write_text(
            json.dumps(tier_sub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for repo in tier_repos:
            # Belt and braces: every emitted site must declare type 1 (JSON CMS)
            # so a client never falls back to the XML parser.
            sites = [{**site, "type": site.get("type", 1)} for site in repo["sites"]]
            config = {"sites": sites}
            # Wide tier only: the client needs the config's own jar to run its
            # type-3 sites. The jar is never downloaded or executed here.
            if repo.get("spider"):
                config = {"spider": repo["spider"], **config}
            (repo_dir / f"{repo['key']}.json").write_text(
                json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    emit_tier(REPO_DIR, SUBSCRIPTION_NAME, repos, subscription)

    reports = output_dir / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "my-vod-multi-report.json").write_text(
        json.dumps(compact_report(report), ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8")
    (reports / "my-vod-multi-report.md").write_text(render_markdown(report), encoding="utf-8")

    if wide_bundle is not None:
        emit_tier(WIDE_REPO_DIR, WIDE_SUBSCRIPTION_NAME,
                  wide_bundle["repos"], wide_bundle["subscription"])
        (reports / WIDE_REPORT_JSON).write_text(
            json.dumps(compact_report(wide_bundle["report"]), ensure_ascii=False,
                       separators=(",", ":")) + "\n", encoding="utf-8")
        (reports / WIDE_REPORT_MD).write_text(render_markdown(wide_bundle["report"]), encoding="utf-8")


METHOD = (
    "Four upstream sources are collected without manual pre-filtering and deduped by normalized URL. "
    "Each config is fetched with a bounded GET; type-1 CMS APIs are extracted without running Spider/JS/JAR. "
    "Each API is probed list -> deterministic search -> detail, then a direct play URL is fetched as a bounded "
    "sample and decoded locally by FFmpeg. Only cms-sample-decoded APIs enter the subscription. "
    "The wide tier additionally passes each config's own type-3 sites and Spider jar address through untouched "
    "for clients that can load the jar; those sites are never fetched, executed or verified by this pipeline."
)


def build(catalog_dir: Path, texts: dict[str, object], upstream_errors: dict | None = None,
          workers: int = 6, slow_ms: int = DEFAULT_SLOW_MS, limit: int = DEFAULT_REPOS_LIMIT,
          base_url: str = BASE_URL) -> tuple[dict, list[dict], dict, dict]:
    """Probe once, then derive both tiers from the same evidence.

    Returns (strict_sub, strict_repos, strict_report, wide_bundle). The wide
    bundle holds the unverified control-plane-passed tier and its own report.
    """
    candidates, candidate_stats = collect_candidates(catalog_dir, texts)
    configs, config_stats = load_configs(candidates, workers=workers)
    apis = [api for config in configs for api in config["apis"]]
    probed = probe_all(apis, workers=workers)
    level_stats: dict[str, int] = {}
    for row in probed:
        level_stats[row["level"]] = level_stats.get(row["level"], 0) + 1
    for config in configs:
        if config["spider_excluded"]:
            level_stats["spider-excluded"] = level_stats.get("spider-excluded", 0) + config["spider_excluded"]
        if not config["apis"] and config["level"] != "config-unreadable":
            level_stats[config["level"]] = level_stats.get(config["level"], 0) + 1
    generated_at = dt.datetime.now(dt.timezone.utc).isoformat()

    config_meta = {
        config["candidate"]["url"]: {
            "spider": config.get("spider", ""),
            "spider_sites": config.get("spider_sites", []),
        }
        for config in configs
    }
    repos, aggregate_stats = aggregate_repos(probed, slow_ms=slow_ms, limit=limit)
    report = build_report(
        generated_at, METHOD, candidate_stats, config_stats,
        level_stats, aggregate_stats, probed, repos, upstream_errors or {}, tier="strict")

    wide_repos, wide_stats = aggregate_repos(
        probed, slow_ms=slow_ms, limit=limit, accepted_levels=WIDE_LEVELS,
        config_meta=config_meta, include_spider=True)
    wide_report = build_report(
        generated_at, METHOD, candidate_stats, config_stats,
        level_stats, wide_stats, probed, wide_repos, upstream_errors or {}, tier="wide")
    wide_bundle = {
        "subscription": build_subscription(wide_repos, base_url, repo_dir=WIDE_REPO_DIR),
        "repos": wide_repos,
        "report": wide_report,
    }
    return build_subscription(repos, base_url), repos, report, wide_bundle


def require_ffmpeg() -> str:
    """Return the ffmpeg executable, or refuse to build an empty subscription.

    Without ffmpeg every API degrades to cms-only, the subscription is silently
    emptied, and the deploy would overwrite a previously good subscription with
    zero entries. Fail loudly instead of publishing a silent regression.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "ffmpeg is required for bounded media sample decoding; refusing to "
            "publish an empty subscription without it")
    return ffmpeg


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-dir", type=Path, default=ROOT / "catalog")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "public")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--slow-ms", type=int, default=DEFAULT_SLOW_MS)
    parser.add_argument("--limit", type=int, default=DEFAULT_REPOS_LIMIT)
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--cache-dir", type=Path, default=None,
                        help="Optional dir with jiji262.md/laoma528.json/lubin776.txt for offline runs")
    args = parser.parse_args()
    if not 1 <= args.workers <= 16:
        parser.error("--workers must be 1..16")
    if args.slow_ms < 1 or args.limit < 1:
        parser.error("--slow-ms and --limit must be positive")
    try:
        require_ffmpeg()
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.cache_dir:
        texts: dict[str, object] = {}
        for source, filename in (("jiji262", "jiji262.md"), ("laoma528", "laoma528.json"), ("lubin776", "lubin776.txt")):
            path = args.cache_dir / filename
            if not path.exists():
                continue
            raw = path.read_text(encoding="utf-8")
            texts[source] = json.loads(raw) if source == "laoma528" else raw
        errors = {}
    else:
        texts, errors = fetch_upstreams()
    subscription, repos, report, wide_bundle = build(
        args.catalog_dir, texts, upstream_errors=errors, workers=args.workers,
        slow_ms=args.slow_ms, limit=args.limit, base_url=args.base_url)
    write_outputs(args.output_dir, subscription, repos, report, wide_bundle=wide_bundle)
    print(f"Strict tier: {len(repos)} repos / {report['summary']['aggregate']['published_sites']} sites; "
          f"subscription={args.output_dir / 'subscriptions' / SUBSCRIPTION_NAME}")
    print(f"Wide tier (UNVERIFIED): {len(wide_bundle['repos'])} repos / "
          f"{wide_bundle['report']['summary']['aggregate']['published_sites']} sites; "
          f"subscription={args.output_dir / 'subscriptions' / WIDE_SUBSCRIPTION_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
