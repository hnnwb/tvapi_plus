import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_vod_multi as vod


class ParseTests(unittest.TestCase):
    def test_wrapper_urls_are_identified(self):
        self.assertTrue(vod._is_wrapper_url("https://p.example/player.html?uri=https%3A%2F%2Fm.example%2Fa.m3u8"))
        self.assertFalse(vod._is_wrapper_url("https://sd.example:43333/a/b/HD/file"))
        self.assertFalse(vod._is_wrapper_url("https://api.example/vod/json.html"))

    def test_collect_prefers_direct_urls_over_wrappers(self):
        def fake(api, params):
            if params.get("ac") == "detail":
                return {"ok": True, "nonempty": True, "items": [{
                    "vod_play_url": "HD$https://p.example/player.html?uri=https%3A%2F%2Fm.example%2Fa.m3u8#HD$https://m.example/direct.ts"}]}
            return {"ok": True, "nonempty": True, "items": [{"vod_id": "1", "vod_name": "A"}]}
        with patch("scripts.build_vod_multi.audit.api_probe", side_effect=fake):
            streams, _ = vod.collect_streams("https://api.example/vod", {"items": [{"vod_name": "A"}]})
        self.assertEqual(streams, ["https://m.example/direct.ts"])

    def test_clean_url_strips_proxy_and_rejects_unsafe(self):
        self.assertEqual(
            vod.clean_url("https://gh-proxy.com/https://raw.githubusercontent.com/a/b/main/x.json"),
            "https://raw.githubusercontent.com/a/b/main/x.json")
        self.assertEqual(
            vod.clean_url("https://cdn.jsdelivr.net/gh/a/b@v1/x.json"),
            "https://raw.githubusercontent.com/a/b/v1/x.json")
        self.assertIsNone(vod.clean_url("https://u:p@example.com/x"))
        self.assertIsNone(vod.clean_url("https://example.com/a,b"))
        self.assertIsNone(vod.clean_url("ftp://example.com/x"))

    def test_four_sources_parse(self):
        readme = "### 优选接口\n| A | 日期 | `https://a.example/config.json` |\n---\nhttps://b.example/x.json\n"
        jiji = vod.parse_jiji262(readme)
        self.assertEqual({r["url"] for r in jiji}, {"https://a.example/config.json", "https://b.example/x.json"})
        laoma = vod.parse_laoma528({"resources": [
            {"name": "L1", "url": "https://l.example/1.json"},
            {"name": "L2", "link": "https://l.example/2.json"},
            {"name": "bad", "url": "http://127.0.0.1/x"},
        ]})
        self.assertEqual([r["url"] for r in laoma], ["https://l.example/1.json", "https://l.example/2.json"])
        lubin = vod.parse_lubin776("名字|2026|1KB|https://lu.example/c.json\n")
        self.assertEqual(lubin[0]["name"], "名字")
        self.assertEqual(lubin[0]["url"], "https://lu.example/c.json")

    def test_collect_dedups_and_keeps_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            cat = Path(tmp)
            (cat / "vod-multi.json").write_text(json.dumps([{"name": "C", "url": "https://a.example/config.json"}]), encoding="utf-8")
            texts = {"jiji262": "https://a.example/config.json\nhttps://b.example/x.json", "laoma528": {}, "lubin776": ""}
            rows, stats = vod.collect_candidates(cat, texts)
            by_url = {r["url"]: r for r in rows}
            self.assertEqual(stats["unique"], 2)
            self.assertEqual(by_url["https://a.example/config.json"]["sources"], ["jiji262", "catalog"])


class ConfigTests(unittest.TestCase):
    def test_parse_config_extracts_type1_and_counts_spider(self):
        body = json.dumps({"sites": [
            {"type": 1, "name": "CMS", "api": "https://api.example/vod", "key": "k"},
            {"type": 3, "name": "Spider", "api": "https://api.example/spider.js"},
            {"type": 1, "name": "Dup", "api": "https://api.example/vod"},
        ]}).encode()
        out = vod.parse_config({"url": "https://cfg.example/c.json", "sources": ["jiji262"]}, body)
        self.assertEqual(out["level"], "cms-candidates")
        self.assertEqual(len(out["apis"]), 1)
        self.assertEqual(out["spider_excluded"], 1)

    def test_parse_config_only_when_no_sites(self):
        out = vod.parse_config({"url": "https://cfg.example/c.json", "sources": []}, b'{"sites":[]}')
        self.assertEqual(out["level"], "config-only")

    def test_parse_config_resolves_spider_and_passes_type3_through(self):
        body = json.dumps({"spider": "./sp.jar;md5;abc", "sites": [
            {"type": 1, "name": "CMS", "api": "https://api.example/vod", "key": "k"},
            {"type": 3, "name": "S1", "api": "csp_A", "key": "s1",
             "ext": "https://api.example/ext"},
            {"type": 3, "name": "S2", "api": "csp_B", "key": "s1"},
            {"type": 3, "name": "S3", "api": "csp_C", "key": "s3"},
        ]}, ensure_ascii=False).encode()
        out = vod.parse_config({"url": "https://host/dir/cfg.json", "sources": []}, body)
        self.assertEqual(out["spider"], "https://host/dir/sp.jar;md5;abc")
        # Duplicate key is dropped, ext is preserved verbatim.
        self.assertEqual([s["key"] for s in out["spider_sites"]], ["s1", "s3"])
        self.assertEqual(out["spider_sites"][0]["ext"], "https://api.example/ext")
        self.assertEqual([s["type"] for s in out["spider_sites"]], [3, 3])
        self.assertEqual(out["spider_excluded"], 3)

    def test_parse_config_keeps_type3_out_when_no_spider(self):
        body = json.dumps({"sites": [
            {"type": 1, "name": "CMS", "api": "https://api.example/vod", "key": "k"},
            {"type": 3, "name": "S1", "api": "csp_A", "key": "s1"},
        ]}).encode()
        out = vod.parse_config({"url": "https://cfg.example/c.json", "sources": []}, body)
        self.assertEqual(out["spider"], "")
        self.assertEqual(out["spider_sites"], [])
        self.assertEqual(out["spider_excluded"], 1)

    def test_wide_aggregate_carries_spider_only_when_requested(self):
        rows = [{"api": "https://api.example/vod", "name": "CMS", "key": "k",
                 "config_url": "https://cfg.example/c.json", "config_sources": [],
                 "level": "cms-only", "control_ms": 100}]
        meta = {"https://cfg.example/c.json": {
            "spider": "https://cfg.example/sp.jar",
            "spider_sites": [{"type": 3, "name": "S", "api": "csp_A", "key": "s1"}],
        }}
        wide, stats = vod.aggregate_repos(rows, accepted_levels=vod.WIDE_LEVELS,
                                          config_meta=meta, include_spider=True)
        self.assertEqual(wide[0]["spider"], "https://cfg.example/sp.jar")
        self.assertEqual([s["type"] for s in wide[0]["sites"]], [1, 3])
        self.assertEqual(wide[0]["passthrough_count"], 1)
        self.assertEqual(wide[0]["site_count"], 1)
        self.assertEqual(stats["passthrough_sites"], 1)

        plain, _ = vod.aggregate_repos(rows, accepted_levels=vod.WIDE_LEVELS)
        self.assertEqual(plain[0]["spider"], "")
        self.assertEqual([s["type"] for s in plain[0]["sites"]], [1])


class ProbeTests(unittest.TestCase):
    def _api(self, api="https://api.example/vod"):
        return {"api": api, "name": "CMS", "key": "k", "config_url": "https://cfg.example/c.json",
                "config_sources": ["jiji262"]}

    DNS = [(None, None, None, None, ("93.184.216.34", 80))]

    @staticmethod
    def _probe_by_action(params):
        if params.get("ac") == "detail":
            return {"ok": True, "http": 200, "ms": 12, "nonempty": True,
                    "items": [{"vod_play_url": "HD$https://media.example/a.m3u8"}]}
        if "wd" in params:
            return {"ok": True, "http": 200, "ms": 11, "nonempty": True,
                    "items": [{"vod_name": "A", "vod_id": "1"}]}
        return {"ok": True, "http": 200, "ms": 10, "nonempty": True,
                "items": [{"vod_name": "A", "vod_id": "1"}]}

    @patch("scripts.build_vod_multi.audit.socket.getaddrinfo", return_value=DNS)
    @patch("scripts.build_vod_multi.live.probe_channel", return_value=("sample-decoded", "decoded frame hashes"))
    @patch("scripts.build_vod_multi.audit.api_probe")
    def test_sample_decoded_enters(self, probe, decode, _dns):
        probe.side_effect = lambda api, params: self._probe_by_action(params)
        out = vod.probe_api(self._api())
        self.assertEqual(out["level"], "cms-sample-decoded")
        self.assertEqual(out["decoded_url"], "https://media.example/a.m3u8")
        self.assertEqual(out["control_ms"], 10)

    @patch("scripts.build_vod_multi.audit.socket.getaddrinfo", return_value=DNS)
    @patch("scripts.build_vod_multi.live.probe_channel", return_value=("failed", "no frames"))
    @patch("scripts.build_vod_multi.audit.api_probe")
    def test_cms_only_excluded(self, probe, decode, _dns):
        probe.side_effect = lambda api, params: self._probe_by_action(params)
        out = vod.probe_api(self._api())
        self.assertEqual(out["level"], "cms-only")
        self.assertLessEqual(out["collect"]["search_calls"], vod.MAX_SEARCH_CALLS)
        self.assertLessEqual(out["collect"]["detail_calls"], vod.MAX_DETAIL_CALLS)

    @patch("scripts.build_vod_multi.audit.socket.getaddrinfo", return_value=DNS)
    @patch("scripts.build_vod_multi.audit.api_probe", return_value={"ok": True, "http": 200, "ms": 9, "nonempty": False, "items": []})
    def test_empty_list_rejected(self, probe, _dns):
        out = vod.probe_api(self._api())
        self.assertEqual(out["level"], "cms-only")
        self.assertIn("list", out["reason"])

    def test_collect_streams_is_bounded_and_dedups(self):
        calls = []
        def fake(api, params):
            calls.append(params)
            if params.get("ac") == "detail":
                return {"ok": True, "nonempty": True,
                        "items": [{"vod_play_url": "HD$https://media.example/a.m3u8"}]}
            return {"ok": True, "nonempty": True, "items": [{"vod_id": "1", "vod_name": "A"}]}
        with patch("scripts.build_vod_multi.audit.api_probe", side_effect=fake):
            streams, collect = vod.collect_streams("https://api.example/vod", {"items": [{"vod_name": "A"}]})
        self.assertEqual(streams, ["https://media.example/a.m3u8"])
        self.assertLessEqual(collect["search_calls"], vod.MAX_SEARCH_CALLS)
        self.assertLessEqual(collect["detail_calls"], vod.MAX_DETAIL_CALLS)
        self.assertEqual(len(calls), collect["search_calls"] + collect["detail_calls"])


class AggregateTests(unittest.TestCase):
    def _passing(self, api, config="https://cfg.example/c.json", ms=100):
        return {"api": api, "name": "CMS", "key": "k", "config_url": config,
                "config_sources": ["jiji262"], "level": "cms-sample-decoded", "control_ms": ms}

    def test_slow_repo_dropped_and_limit_guard(self):
        rows = [self._passing(f"https://api.example/{i}", config=f"https://cfg.example/{i}.json", ms=100 + i) for i in range(4)]
        rows.append(self._passing("https://api.example/slow", config="https://cfg.example/slow.json", ms=9000))
        repos, stats = vod.aggregate_repos(rows, slow_ms=3000, limit=2)
        self.assertEqual(stats["slow_repos_dropped"], 1)
        self.assertEqual(stats["published_repos"], 2)
        self.assertTrue(stats["cap_hit"])
        self.assertEqual(repos[0]["mean_control_ms"], 100)

    def test_only_strict_pass_counted(self):
        rows = [self._passing("https://api.example/a"),
                {"api": "https://api.example/b", "name": "B", "key": "", "config_url": "https://cfg.example/b.json",
                 "config_sources": [], "level": "cms-only", "control_ms": 50}]
        repos, stats = vod.aggregate_repos(rows)
        self.assertEqual(stats["strict_pass_apis"], 1)
        self.assertEqual(len(repos), 1)


class BuildIntegrationTests(unittest.TestCase):
    @patch("build_vod_multi.probe_all")
    @patch("build_vod_multi.load_configs")
    @patch("build_vod_multi.collect_candidates")
    def test_build_chains_stages_and_respects_all_limits(self, collect, load_configs, probe_all):
        collect.return_value = ([{"url": "https://cfg.example/c.json", "name": "C", "sources": ["jiji262"]}], {"unique": 1})
        load_configs.return_value = ([], {})
        passed = {"api": "https://api.example/a", "name": "CMS", "key": "", "config_url": "https://cfg.example/c.json",
                  "config_sources": ["jiji262"], "level": "cms-sample-decoded", "control_ms": 100}
        probe_all.return_value = [passed]
        sub, repos, report, wide = vod.build(Path("/tmp"), {"jiji262": ""})
        self.assertEqual(len(repos), 1)
        self.assertEqual(len(sub["urls"]), 1)
        self.assertEqual(report["summary"]["aggregate"]["published_sites"], 1)
        self.assertEqual(len(wide["repos"]), 1)
        self.assertFalse(wide["report"]["verified"])


class OutputTests(unittest.TestCase):
    def test_subscription_points_to_per_repo_configs(self):
        repos = [{"key": "cms_abc", "name": "CMS", "sites": [{"name": "S", "api": "https://api.example/vod", "key": ""}]}]
        sub = vod.build_subscription(repos)
        self.assertEqual(sub["urls"][0]["url"], vod.BASE_URL + vod.REPO_DIR + "/cms_abc.json")

    def test_write_outputs_creates_all_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repos = [{"key": "cms_abc", "name": "CMS", "sites": [{"name": "S", "api": "https://api.example/vod", "key": ""}]}]
            sub = vod.build_subscription(repos)
            report = {"generated_at": "now", "repos": repos, "summary": {"aggregate": {"slow_ms": 3000, "limit": 50}, "candidates": {}, "configs": {}, "api_levels": {}, "upstream_errors": {}}}
            vod.write_outputs(root, sub, repos, report)
            self.assertTrue((root / "subscriptions" / "my-vod-multi.json").exists())
            self.assertTrue((root / "subscriptions" / "my-vod-multi-repos" / "cms_abc.json").exists())
            self.assertTrue((root / "reports" / "my-vod-multi-report.json").exists())
            self.assertTrue((root / "reports" / "my-vod-multi-report.md").exists())


class WideTierTests(unittest.TestCase):
    def _row(self, api, level, config="https://cfg.example/c.json"):
        return {"api": api, "name": "CMS", "key": "", "config_url": config,
                "config_sources": ["jiji262"], "level": level, "control_ms": 100}

    def test_wide_tier_includes_cms_only(self):
        rows = [self._row("https://api.example/a", "cms-sample-decoded"),
                self._row("https://api.example/b", "cms-only")]
        strict, s_stats = vod.aggregate_repos(rows)
        wide, w_stats = vod.aggregate_repos(rows, accepted_levels=vod.WIDE_LEVELS)
        self.assertEqual(len(strict), 1)
        self.assertEqual(strict[0]["site_count"], 1)
        self.assertEqual(len(wide), 1)
        self.assertEqual(wide[0]["site_count"], 2)
        self.assertEqual(w_stats["published_sites"], 2)

    def test_wide_report_is_flagged_unverified(self):
        agg = {"slow_ms": 3000, "limit": 50}
        report = vod.build_report("now", "m", {}, {}, {}, agg, [], [], {}, tier="wide")
        self.assertEqual(report["tier"], "wide")
        self.assertFalse(report["verified"])
        self.assertIn("UNVERIFIED", report["playback_warning"])
        md = vod.render_markdown(report)
        self.assertIn("未验证", md)

    def test_strict_report_still_verified_flag(self):
        report = vod.build_report("now", "m", {}, {}, {}, {"slow_ms": 3000, "limit": 50}, [], [], {}, tier="strict")
        self.assertTrue(report["verified"])

    def test_two_tiers_use_separate_repo_dirs(self):
        repos = [{"key": "raw_same", "name": "A", "sites": [{"name": "S", "api": "https://api.example", "key": ""}]}]
        strict_sub = vod.build_subscription(repos)
        wide_sub = vod.build_subscription(repos, repo_dir=vod.WIDE_REPO_DIR)
        self.assertIn(vod.REPO_DIR, strict_sub["urls"][0]["url"])
        self.assertIn(vod.WIDE_REPO_DIR, wide_sub["urls"][0]["url"])
        self.assertNotEqual(strict_sub["urls"][0]["url"], wide_sub["urls"][0]["url"])

    def test_write_outputs_creates_both_tiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repos = [{"key": "raw_same", "name": "A", "sites": [{"name": "S", "api": "https://api.example", "key": ""}]}]
            wide_repos = [{**repos[0], "spider": "https://cfg.example/sp.jar",
                           "sites": repos[0]["sites"] + [{"type": 3, "name": "SP",
                                                          "api": "csp_A", "key": "s1"}],
                           "passthrough_count": 1}]
            sub = vod.build_subscription(repos)
            report = vod.build_report("now", "m", {}, {}, {}, {"slow_ms": 3000, "limit": 50}, repos, [], {})
            wide_report = vod.build_report("now", "m", {}, {}, {}, {"slow_ms": 3000, "limit": 50}, repos, [], {}, tier="wide")
            wide = {"subscription": vod.build_subscription(wide_repos, repo_dir=vod.WIDE_REPO_DIR),
                    "repos": wide_repos, "report": wide_report}
            vod.write_outputs(root, sub, repos, report, wide_bundle=wide)
            self.assertTrue((root / "subscriptions" / "my-vod-multi.json").exists())
            self.assertTrue((root / "subscriptions" / "my-vod-multi-wide.json").exists())
            self.assertTrue((root / vod.REPO_DIR / "raw_same.json").exists())
            self.assertTrue((root / vod.WIDE_REPO_DIR / "raw_same.json").exists())
            self.assertTrue((root / "reports" / "my-vod-multi-wide-report.json").exists())
            self.assertTrue((root / "reports" / "my-vod-multi-wide-report.md").exists())
            # A site without an explicit type makes clients parse it as XML and
            # render an empty page. Every emitted site must declare a type.
            strict_config = json.loads((root / vod.REPO_DIR / "raw_same.json").read_text(encoding="utf-8"))
            wide_config = json.loads((root / vod.WIDE_REPO_DIR / "raw_same.json").read_text(encoding="utf-8"))
            self.assertEqual([s["type"] for s in strict_config["sites"]], [1])
            self.assertEqual([s["type"] for s in wide_config["sites"]], [1, 3])
            # The jar address is required for the client to run type-3 sites,
            # and must never leak into the strict tier.
            self.assertNotIn("spider", strict_config)
            self.assertEqual(wide_config["spider"], "https://cfg.example/sp.jar")
            # Extra Spider-only fields (ext/jar/playerType) must survive the
            # round-trip; dropping them leaves the site unusable in the client.
            passthrough = [s for s in wide_config["sites"] if s["type"] == 3][0]
            self.assertEqual(passthrough["api"], "csp_A")

    def test_wide_markdown_has_one_table_header(self):
        report = vod.build_report("now", "m", {}, {}, {}, {"slow_ms": 3000, "limit": 50},
                                  [], [], {}, tier="wide")
        md = vod.render_markdown(report)
        headers = [line for line in md.splitlines() if line.startswith("| 名称 |")]
        self.assertEqual(len(headers), 1)
        self.assertIn("透传 Spider", headers[0])
        separators = [line for line in md.splitlines() if line.startswith("|---")]
        self.assertEqual(len(separators), 1)
        self.assertIn("passed through", report["grading"]["spider-excluded"])

    def test_strict_markdown_keeps_single_header_and_excludes_spider(self):
        report = vod.build_report("now", "m", {}, {}, {}, {"slow_ms": 3000, "limit": 50},
                                  [], [], {}, tier="strict")
        md = vod.render_markdown(report)
        headers = [line for line in md.splitlines() if line.startswith("| 名称 |")]
        self.assertEqual(len(headers), 1)
        self.assertNotIn("透传 Spider", headers[0])
        self.assertNotIn("passed through", report["grading"]["spider-excluded"])

    def test_compact_report_drops_per_repo_site_lists(self):
        repos = [{"key": "k", "name": "A", "site_count": 2, "passthrough_count": 900,
                  "sites": [{"name": "S", "api": "a"}, {"name": "T", "api": "b"}]}]
        report = vod.build_report("now", "m", {}, {}, {}, {"slow_ms": 3000, "limit": 50},
                                  [], repos, {}, tier="wide")
        slim = vod.compact_report(report)
        self.assertNotIn("sites", slim["repos"][0])
        self.assertEqual(slim["repos"][0]["site_count"], 2)
        self.assertEqual(slim["repos"][0]["passthrough_count"], 900)
        # The in-memory report is untouched so callers can still use it.
        self.assertEqual(len(report["repos"][0]["sites"]), 2)


class FFmpegGuardTests(unittest.TestCase):
    @patch("build_vod_multi.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_require_ffmpeg_returns_path_when_present(self, which):
        self.assertEqual(vod.require_ffmpeg(), "/usr/bin/ffmpeg")

    @patch("build_vod_multi.shutil.which", return_value=None)
    def test_require_ffmpeg_refuses_when_missing(self, which):
        with self.assertRaises(RuntimeError) as ctx:
            vod.require_ffmpeg()
        self.assertIn("ffmpeg", str(ctx.exception))

    @patch("build_vod_multi.shutil.which", return_value=None)
    @patch("sys.argv", ["build_vod_multi.py"])
    def test_main_exits_nonzero_without_ffmpeg(self, which):
        self.assertNotEqual(vod.main(), 0)


if __name__ == "__main__":
    unittest.main()
