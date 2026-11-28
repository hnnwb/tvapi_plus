import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live
import merge_custom_live_shards
import prepare_custom_live_scan
import probe_custom_live_shard
import publish_custom_live


class FrozenCustomLiveScanTests(unittest.TestCase):
    def _snapshot(self, root: Path) -> tuple[Path, dict]:
        rows = [
            {
                "fingerprint": prepare_custom_live_scan._fingerprint("https://one.test/live.m3u8"),
                "shard_index": 0, "name": "CCTV1 综合", "url": "https://one.test/live.m3u8",
                "source_id": "feed-a", "source_name": "Feed A", "source_url": "https://repo.test/a",
                "source_feed_url": "https://feed.test/a.m3u", "catalog_status": "ok",
                "group_hint": "CCTV", "tvg_id": "cctv1", "logo": "", "country": "cn",
                "group": "央视", "alternatives": [],
            },
            {
                "fingerprint": prepare_custom_live_scan._fingerprint("https://two.test/live.m3u8"),
                "shard_index": 1, "name": "卫视新闻", "url": "https://two.test/live.m3u8",
                "source_id": "feed-a", "source_name": "Feed A", "source_url": "https://repo.test/a",
                "source_feed_url": "https://feed.test/a.m3u", "catalog_status": "ok",
                "group_hint": "卫视", "tvg_id": "satellite-news", "logo": "", "country": "cn",
                "group": "卫视", "alternatives": [],
            },
        ]
        snapshot = {
            "schema_version": 1, "generated_at": "2026-11-28T00:00:00+00:00",
            "shard_count": 2, "candidate_count": 2, "shard_candidate_counts": [1, 1],
            "source_summary": {"ok": 1, "failed": 1}, "selected_source_count": 2,
            "selected_source_ids": ["feed-a", "feed-b"],
            "sources": [
                {"id": "feed-a", "name": "Feed A", "fetch_status": "ok",
                 "catalog_source_reference": "https://repo.test/a",
                 "catalog_feed_reference": "https://feed.test/a.m3u", "parsed": 2},
                {"id": "feed-b", "name": "Feed B", "fetch_status": "failed",
                 "catalog_source_reference": "https://repo.test/b",
                 "catalog_feed_reference": "https://feed.test/b.m3u", "parsed": 0,
                 "fetch_attempts": 1, "error": "HTTPError: HTTP Error 403: Forbidden"},
            ],
            "selection_policy": {
                "channel_groups": live.GROUP_ORDER,
                "channel_probe_budget_seconds": 15,
                "channel_probe_timeout_seconds": 8,
                "max_channel_probe_bytes": 262144,
                "max_channel_probe_run_seconds": 12600,
            },
            "excluded_sources": [], "dedupe_summary": {}, "channels": rows,
        }
        snapshot["scan_id"] = hashlib.sha256(prepare_custom_live_scan._canonical_bytes(snapshot)).hexdigest()
        path = root / "scan-input.json"
        path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path, snapshot

    def test_prepare_rejects_missing_source_report_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "config.json"
            config_path.write_text(json.dumps({"test": True}), encoding="utf-8")
            source_rows = [{"id": "feed-a", "fetch_status": "ok"}]
            with mock.patch.object(prepare_custom_live_scan.live, "validate_config",
                                   return_value={"selected_sources": 2}):
                with mock.patch.object(prepare_custom_live_scan.live, "collect_candidates",
                                       return_value=([], {"sources": source_rows})):
                    with self.assertRaisesRegex(ValueError, "returned 1 reports for 2 selected feeds"):
                        prepare_custom_live_scan.prepare(config_path, root / "catalog", root / "out",
                                                         shard_count=2, workers=1)

    def test_snapshot_validator_accepts_reported_source_failure_but_keeps_full_candidate_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, snapshot = self._snapshot(root)
            validation = prepare_custom_live_scan.validate_snapshot(snapshot)
            self.assertEqual(validation["candidate_count"], 2)
            self.assertEqual(validation["selected_source_count"], 2)
            self.assertEqual(snapshot["source_summary"], {"ok": 1, "failed": 1})
            self.assertTrue(all(row["source_id"] == "feed-a" for row in snapshot["channels"]))

    def test_prepare_freezes_successful_feeds_when_another_feed_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "config.json"
            config = {
                "source_ids": ["feed-a", "feed-b"], "excluded_source_ids": {},
                "policy": {"channel_groups": live.GROUP_ORDER,
                           "channel_probe_budget_seconds": 15,
                           "max_channel_probe_run_seconds": 12600},
            }
            config_path.write_text(json.dumps(config), encoding="utf-8")
            source_rows = [
                {"id": "feed-a", "name": "Feed A", "fetch_status": "ok",
                 "catalog_source_reference": "https://repo.test/a",
                 "catalog_feed_reference": "https://feed.test/a.m3u", "parsed": 2},
                {"id": "feed-b", "name": "Feed B", "fetch_status": "failed",
                 "catalog_source_reference": "https://repo.test/b",
                 "catalog_feed_reference": "https://feed.test/b.m3u", "parsed": 0,
                 "fetch_attempts": 3, "error": "HTTPError: HTTP Error 403: Forbidden"},
            ]
            candidate = live.Channel(
                name="CCTV1", url="https://one.test/live.m3u8", source_id="feed-a",
                source_name="Feed A", source_url="https://repo.test/a", catalog_status="ok",
                group="央视", source_feed_url="https://feed.test/a.m3u",
            )
            with mock.patch.object(prepare_custom_live_scan.live, "validate_config",
                                   return_value={"selected_sources": 2}):
                with mock.patch.object(prepare_custom_live_scan.live, "collect_candidates",
                                       return_value=([candidate], {"sources": source_rows,
                                                                   "summary": {"ok": 1, "failed": 1}})):
                    result = prepare_custom_live_scan.prepare(config_path, root / "catalog", root / "out",
                                                              shard_count=1, workers=1)
            snapshot = json.loads((root / "out/scan-input.json").read_text(encoding="utf-8"))
            self.assertEqual(result["candidate_count"], 1)
            self.assertEqual(snapshot["source_summary"], {"ok": 1, "failed": 1})
            self.assertEqual(snapshot["sources"][1]["fetch_status"], "failed")
            self.assertEqual(prepare_custom_live_scan.validate_snapshot(snapshot)["candidate_count"], 1)

    def test_snapshot_validator_rejects_changed_source_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, snapshot = self._snapshot(root)
            self.assertEqual(prepare_custom_live_scan.validate_snapshot(snapshot)["candidate_count"], 2)
            corrupted = json.loads(json.dumps(snapshot))
            corrupted["selected_source_ids"] = ["other-feed"]
            with self.assertRaisesRegex(ValueError, "selected source IDs"):
                prepare_custom_live_scan.validate_snapshot(corrupted)

    def test_frozen_shards_merge_publish_only_sample_decoded_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot_path, snapshot = self._snapshot(root)
            shard_dir = root / "shards"
            shard_dir.mkdir()
            raw_snapshot = snapshot_path.read_bytes()
            snapshot_hash = hashlib.sha256(raw_snapshot).hexdigest()

            for index, row in enumerate(snapshot["channels"]):
                fake_channel = live.Channel(
                    name=row["name"], url=row["url"], source_id=row["source_id"],
                    source_name=row["source_name"], source_url=row["source_url"],
                    catalog_status=row["catalog_status"], group_hint=row["group_hint"],
                    tvg_id=row["tvg_id"], logo=row["logo"], country=row["country"],
                    group=row["group"], source_feed_url=row["source_feed_url"],
                )
                with mock.patch.object(live, "probe_channels", autospec=True) as probe:
                    def decoded(channels, **kwargs):
                        for channel in channels:
                            channel.status = "sample-decoded" if channel.name.startswith("CCTV") else "failed"
                            channel.status_detail = "synthetic fixture"
                        return {"selected_for_probe": len(channels), "sample_decoded": sum(c.status == "sample-decoded" for c in channels),
                                "failed": sum(c.status == "failed" for c in channels), "not_tested": 0}
                    probe.side_effect = decoded
                    result = probe_custom_live_shard.run(snapshot_path, shard_dir, index, workers=1)
                self.assertEqual(result["assigned_count"], 1)
                report = json.loads((shard_dir / f"shard-{index}.json").read_text(encoding="utf-8"))
                self.assertEqual(report["snapshot_sha256"], snapshot_hash)
                self.assertEqual(len(report["results"]), 1)
                self.assertIn(report["results"][0]["status"], {"sample-decoded", "failed"})

            merged_dir = root / "merged"
            merged = merge_custom_live_shards.merge(snapshot_path, shard_dir, merged_dir, expected_shards=2)
            self.assertEqual(merged["limits"]["selected_source_count"], 2)
            self.assertEqual(merged["source_summary"], {"ok": 1, "failed": 1})
            self.assertEqual(merged["summary"]["not_tested"], 0)
            self.assertEqual(merged["summary"]["sample_decoded"], 1)
            site_dir = root / "site"
            status = publish_custom_live.publish(merged_dir, site_dir)
            self.assertEqual(status["published_channel_count"], 1)
            self.assertEqual(publish_custom_live.m3u_urls(site_dir / "custom-live.m3u"), ["https://one.test/live.m3u8"])
            self.assertEqual(publish_custom_live.txt_urls(site_dir / "custom-live.txt"), ["https://one.test/live.m3u8"])
            self.assertEqual(status["scan_id"], snapshot["scan_id"])

    def test_merge_rejects_a_shard_for_another_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot_path, snapshot = self._snapshot(root)
            shard_dir = root / "shards"
            shard_dir.mkdir()
            for index, row in enumerate(snapshot["channels"]):
                (shard_dir / f"shard-{index}.json").write_text(json.dumps({
                    "schema_version": 1, "scan_id": snapshot["scan_id"], "snapshot_sha256": "wrong",
                    "shard_index": index, "shard_count": 2, "assigned_count": 1,
                    "results": [{"fingerprint": row["fingerprint"], "status": "failed"}],
                }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "snapshot hash/count"):
                merge_custom_live_shards.merge(snapshot_path, shard_dir, root / "merged", expected_shards=2)


if __name__ == "__main__":
    unittest.main()
