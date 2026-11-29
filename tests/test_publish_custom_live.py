import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live
import publish_custom_live
import preserve_custom_live


class PublishCustomLiveTests(unittest.TestCase):
    def _fixtures(self, root: Path):
        source = root / "input"
        (source / "reports").mkdir(parents=True)
        rows = [
            live.Channel("CCTV1", "https://stream.test/a.m3u8", "a", "A", "https://repo/a", "ok", group="央视", status="sample-decoded"),
            live.Channel("卫视", "https://stream.test/b.m3u8", "b", "B", "https://repo/b", "ok", group="卫视", status="sample-decoded"),
            live.Channel("失败", "https://stream.test/c.m3u8", "c", "C", "https://repo/c", "ok", group="其他频道", status="failed"),
        ]
        urls = [row.url for row in rows[:2]]
        (source / "custom-live-sample-decoded.m3u").write_text(live.m3u_text(rows[:2], "now"), encoding="utf-8")
        (source / "custom-live-sample-decoded.txt").write_text(live.txt_text(rows[:2]), encoding="utf-8")
        doc_rows = [live.row_document(row) for row in rows]
        report = {
            "schema_version": 1,
            "scan_id": "test-scan",
            "generated_at": "now",
            "limits": {"selected_source_count": 3},
            "selection_policy": {"selected_sources": 3},
            "source_summary": {"ok": 2, "failed": 1},
            "selected_source_ids": ["one", "two", "three"],
            "sources": [{"id": "one", "fetch_status": "ok", "parsed": 4},
                        {"id": "two", "fetch_status": "ok", "parsed": 3},
                        {"id": "three", "fetch_status": "failed", "name": "Unavailable feed",
                         "fetch_attempts": 3, "error": "HTTPError: HTTP Error 403: Forbidden"}],
            "summary": {"unique_channels": 3, "selected_for_probe": 3, "not_tested": 0,
                        "sample_decoded": 2, "sample_decoded_playlist_channels": 2,
                        "failed": 1, "probe_method": "bounded decode",
                        "shards_complete": 2, "shard_count": 2},
            "channels": doc_rows,
        }
        (source / "reports/custom-live-status.json").write_text(json.dumps(report), encoding="utf-8")
        return source, urls, report

    def test_publishes_with_daily_live_prefix_and_validates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _, _ = self._fixtures(root)
            site = root / "site"
            status = publish_custom_live.publish(source, site, prefix="daily-live")
            names = preserve_custom_live.files_for("daily-live")
            self.assertEqual(status["playlist_prefix"], "daily-live")
            for name in names:
                self.assertTrue((site / name).exists(), name)
            self.assertIn("daily-live.m3u", status["playlist_sha256"])
            validated = preserve_custom_live.validate(*[(site / n).read_bytes() for n in names], prefix="daily-live")
            self.assertEqual(validated["published_channel_count"], 2)

    def test_publishes_only_rows_matching_successful_report_fingerprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, urls, report = self._fixtures(root)
            site = root / "site"
            status = publish_custom_live.publish(source, site)
            self.assertEqual(status["published_channel_count"], 2)
            self.assertEqual(status["playlist_sha256"]["custom-live.m3u"], __import__("hashlib").sha256((site / "custom-live.m3u").read_bytes()).hexdigest())
            self.assertEqual(status["playlist_sha256"]["custom-live.txt"], __import__("hashlib").sha256((site / "custom-live.txt").read_bytes()).hexdigest())
            self.assertEqual(publish_custom_live.m3u_urls(site / "custom-live.m3u"), urls)
            self.assertEqual(publish_custom_live.txt_urls(site / "custom-live.txt"), urls)
            self.assertEqual(status["selected_source_count"], 3)
            self.assertEqual(status["successful_source_count"], 2)
            self.assertEqual(status["failed_source_count"], 1)
            self.assertEqual(status["source_failures"][0]["id"], "three")
            self.assertIn("not counted as scanned", status["source_coverage_note"])

    def test_refuses_inconsistent_source_status_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _, report = self._fixtures(root)
            report["source_summary"] = {"ok": 3}
            (source / "reports/custom-live-status.json").write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source summary"):
                publish_custom_live.publish(source, root / "site")

    def test_refuses_incomplete_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _, report = self._fixtures(root)
            report["summary"]["not_tested"] = 1
            (source / "reports/custom-live-status.json").write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "partial scan"):
                publish_custom_live.publish(source, root / "site")

    def test_refuses_playlist_url_not_present_in_successful_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _, report = self._fixtures(root)
            wrong = live.Channel("wrong", "https://stream.test/wrong.m3u8", "a", "A", "https://repo/a", "ok", group="央视")
            (source / "custom-live-sample-decoded.m3u").write_text(live.m3u_text([wrong, live.Channel("x", "https://stream.test/b.m3u8", "b", "B", "https://repo/b", "ok", group="卫视")], "now"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "do not exactly match"):
                publish_custom_live.publish(source, root / "site")

    def test_preserver_keeps_previous_files_and_refuses_partial_remote_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _, _ = self._fixtures(root)
            site = root / "site"
            m3u_bytes = (source / "custom-live-sample-decoded.m3u").read_bytes()
            txt_bytes = (source / "custom-live-sample-decoded.txt").read_bytes()
            files = {
                "custom-live.m3u": m3u_bytes,
                "custom-live.txt": txt_bytes,
                "custom-live-status.json": json.dumps({
                    "published_channel_count": 2,
                    "playlist_sha256": {
                        "custom-live.m3u": __import__("hashlib").sha256(m3u_bytes).hexdigest(),
                        "custom-live.txt": __import__("hashlib").sha256(txt_bytes).hexdigest(),
                    },
                }).encode(),
            }
            from unittest import mock
            with mock.patch.object(preserve_custom_live, "fetch", side_effect=lambda name: files[name]):
                self.assertTrue(preserve_custom_live.preserve(site, prefixes=("custom-live",)))
                for name, value in files.items():
                    self.assertEqual((site / name).read_bytes(), value)
            with mock.patch.object(preserve_custom_live, "fetch", side_effect=[files["custom-live.m3u"], None, files["custom-live-status.json"]]):
                with self.assertRaisesRegex(RuntimeError, "incomplete"):
                    preserve_custom_live.preserve(root / "other", prefixes=("custom-live",))


    def _snapshot(self, root: Path, entries: list[dict]) -> Path:
        path = root / "local-verified.json"
        payload = {"schema_version": 1, "verified_at": "2026-11-29T07:00:00+00:00",
                   "network": "mainland network (test)", "entries": entries}
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_merges_dated_local_verified_channels_into_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, urls, _ = self._fixtures(root)
            extra = "https://stream.test/hunan.m3u8"
            snapshot = self._snapshot(root, [{
                "name": "湖南卫视", "group": "卫视", "url": extra, "tvg_id": "",
                "url_fingerprint": publish_custom_live.fingerprint(extra),
                "channel_status": "sample-decoded", "channel_status_detail": "bounded decode",
                "catalog_source_id": "x"}])
            site = root / "site"
            status = publish_custom_live.publish(source, site, snapshot)
            self.assertEqual(status["published_channel_count"], 3)
            self.assertEqual(status["ci_sample_decoded_count"], 2)
            self.assertEqual(status["local_verified_count"], 1)
            self.assertEqual(status["local_verified_at"], "2026-11-29T07:00:00+00:00")
            published = publish_custom_live.m3u_urls(site / "custom-live.m3u")
            self.assertIn(extra, published)
            self.assertEqual(len(published), 3)
            self.assertEqual(published, publish_custom_live.txt_urls(site / "custom-live.txt"))
            self.assertEqual(status["group_counts"], {"卫视": 2, "央视": 1})

    def test_ignores_local_snapshot_channels_already_published_by_the_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, urls, _ = self._fixtures(root)
            snapshot = self._snapshot(root, [{
                "name": "CCTV1", "group": "央视", "url": urls[0], "tvg_id": "",
                "url_fingerprint": publish_custom_live.fingerprint(urls[0]),
                "channel_status": "sample-decoded", "channel_status_detail": "bounded decode"}])
            status = publish_custom_live.publish(source, root / "site", snapshot)
            self.assertEqual(status["published_channel_count"], 2)
            self.assertEqual(status["local_verified_count"], 0)

    def test_refuses_local_snapshot_with_mismatched_fingerprint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _, _ = self._fixtures(root)
            snapshot = self._snapshot(root, [{
                "name": "湖南卫视", "group": "卫视", "url": "https://stream.test/hunan.m3u8", "tvg_id": "",
                "url_fingerprint": "0" * 64, "channel_status": "sample-decoded",
                "channel_status_detail": "bounded decode"}])
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                publish_custom_live.publish(source, root / "site", snapshot)


if __name__ == "__main__":
    unittest.main()
