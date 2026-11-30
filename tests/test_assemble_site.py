import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts import assemble_site as asm


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def populate_site(site: Path) -> None:
    """Create a minimal but internally consistent published site."""
    for relative in asm.REQUIRED_FILES:
        path = site / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}" if relative.endswith(".json") else "content", encoding="utf-8")

    for subscription, repo_dir, report, tier in asm.TIERS:
        name = "repo_a.json"
        write_json(site / subscription, {"urls": [
            {"name": "repo", "url": "https://example.com/" + repo_dir + "/" + name}
        ]})
        write_json(site / repo_dir / name, {"sites": [{"name": "A"}]})
        write_json(site / report, {
            "tier": tier,
            "summary": {"aggregate": {"published_repos": 1}},
        })

    for prefix in asm.LIVE_PREFIXES:
        m3u = site / f"{prefix}.m3u"
        txt = site / f"{prefix}.txt"
        m3u.write_text("#EXTM3U\n#EXTINF:-1,Channel\nhttps://example.com/a.ts\n", encoding="utf-8")
        txt.write_text("Channel,https://example.com/a.ts\n", encoding="utf-8")
        write_json(site / f"{prefix}-status.json", {"playlist_sha256": {
            m3u.name: hashlib.sha256(m3u.read_bytes()).hexdigest(),
            txt.name: hashlib.sha256(txt.read_bytes()).hexdigest(),
        }})


class ProbeStatusTests(unittest.TestCase):
    def test_slim_index_keeps_only_ui_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "probe-report.json"
            write_json(report, {
                "generated_at": "2026-11-30T00:00:00Z",
                "probes": [{
                    "id": "a", "status": "ok", "stale": False,
                    "checked_at": "2026-11-30T01:00:00Z",
                    "last_success_at": "2026-11-30T01:00:00Z",
                    "configured_url": "https://example.com/very/long/url",
                    "attempts": [{"x": 1}],
                }],
            })
            slim = asm.build_probe_status(report)
            self.assertEqual(slim["generated_at"], "2026-11-30T00:00:00Z")
            self.assertEqual(set(slim["probes"][0]), {
                "id", "status", "stale", "checked_at", "last_success_at"})
            self.assertLess(len(json.dumps(slim)), len(json.dumps({
                "generated_at": "2026-11-30T00:00:00Z", "probes": [
                    {"id": "a", "status": "ok", "stale": False,
                     "checked_at": "2026-11-30T01:00:00Z",
                     "last_success_at": "2026-11-30T01:00:00Z",
                     "configured_url": "https://example.com/very/long/url",
                     "attempts": [{"x": 1}]}]})))

    def test_missing_report_produces_empty_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            slim = asm.build_probe_status(Path(tmp) / "missing.json")
            self.assertEqual(slim["probes"], [])


class VerifyTests(unittest.TestCase):
    def test_complete_site_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            asm.verify(site)

    def test_missing_wide_tier_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            (site / "subscriptions/my-vod-multi-wide.json").unlink()
            with self.assertRaisesRegex(RuntimeError, "my-vod-multi-wide.json"):
                asm.verify(site)

    def test_missing_strict_report_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            (site / "reports/my-vod-multi-report.json").unlink()
            with self.assertRaisesRegex(RuntimeError, "my-vod-multi-report.json"):
                asm.verify(site)

    def test_missing_live_playlist_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            (site / "my-live.m3u").unlink()
            with self.assertRaisesRegex(RuntimeError, "my-live.m3u"):
                asm.verify(site)

    def test_repo_count_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            report = site / "reports/my-vod-multi-report.json"
            body = json.loads(report.read_text(encoding="utf-8"))
            body["summary"]["aggregate"]["published_repos"] = 2
            write_json(report, body)
            with self.assertRaisesRegex(RuntimeError, "repo count"):
                asm.verify(site)

    def test_wrong_tier_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            report = site / "reports/my-vod-multi-wide-report.json"
            body = json.loads(report.read_text(encoding="utf-8"))
            body["tier"] = "strict"
            write_json(report, body)
            with self.assertRaisesRegex(RuntimeError, "tier"):
                asm.verify(site)

    def test_live_checksum_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            (site / "daily-live.txt").write_text("tampered\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                asm.verify(site)

    def test_malformed_json_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            populate_site(site)
            (site / "configs.json").write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "not valid JSON"):
                asm.verify(site)


class AssembleTests(unittest.TestCase):
    def test_assemble_emits_static_files_and_slim_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            asm.assemble(site)
            for name in ("index.html", "styles.css", "app.js", "configs.json",
                         "probe-status.json", "subscriptions/tvbox-multi.json",
                         "catalog/live.json"):
                self.assertTrue((site / name).is_file(), name)
            slim = json.loads((site / "probe-status.json").read_text(encoding="utf-8"))
            self.assertIsInstance(slim["probes"], list)


class WorkflowContractTests(unittest.TestCase):
    """Guard against a deploy path silently dropping published artifacts.

    Every workflow that uploads a Pages artifact must assemble through the
    shared script, verify afterward, and either build or preserve both VOD
    tiers. The original P0 bug was two workflows that did none of these.
    """
    WORKFLOWS = (
        "catalog-check.yml",
        "custom-live.yml",
        "pages.yml",
        "reclassify-custom-live.yml",
    )

    def test_every_deploy_path_assembles_and_verifies(self):
        for name in self.WORKFLOWS:
            with self.subTest(workflow=name):
                text = (asm.ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
                self.assertIn("assemble_site.py --site-dir _site", text, name)
                self.assertIn("--verify", text, name)

    def test_every_deploy_path_sources_both_vod_tiers(self):
        for name in self.WORKFLOWS:
            with self.subTest(workflow=name):
                text = (asm.ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
                self.assertTrue(
                    "preserve_vod_multi.py --site-dir _site" in text
                    or "build_vod_multi.py --workers 8 --output-dir _site" in text,
                    f"{name} neither builds nor preserves the VOD tiers",
                )

    def test_pages_and_reclassify_preserve_vod_tiers(self):
        for name in ("pages.yml", "reclassify-custom-live.yml"):
            with self.subTest(workflow=name):
                text = (asm.ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
                self.assertIn("preserve_vod_multi.py --site-dir _site", text, name)

    def test_only_deploy_jobs_hold_the_pages_lock(self):
        for name in self.WORKFLOWS:
            with self.subTest(workflow=name):
                text = (asm.ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
                # A workflow-level block has no indentation; a job-level block
                # is indented under the job name. Only the latter is allowed.
                for index, line in enumerate(text.splitlines()):
                    if line == "concurrency:":
                        self.fail(f"{name} has a workflow-level Pages lock (line {index + 1})")


if __name__ == "__main__":
    unittest.main()
