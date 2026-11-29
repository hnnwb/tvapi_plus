import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live
import reclassify_custom_live as reclassify


class ReclassifyCustomLiveTests(unittest.TestCase):
    def test_reclassifies_vod_titles_into_other_and_rewrites_both_playlists(self):
        rows = [
            live.Channel("CCTV-1 综合", "https://stream.test/a.m3u8", "s", "source", "https://repo.test", "ok", group="央视", status="sample-decoded"),
            live.Channel("北京电视台新闻频道", "https://stream.test/b.m3u8", "s", "source", "https://repo.test", "ok", group="地方频道", status="sample-decoded"),
            live.Channel("1930年代经典电影", "https://stream.test/c.m3u8", "s", "source", "https://repo.test", "ok", group="地方频道", status="sample-decoded"),
            live.Channel("24 Hour Free Movies", "https://stream.test/d.m3u8", "s", "source", "https://repo.test", "ok", group="特色频道", status="sample-decoded"),
            live.Channel("CHC电影", "https://stream.test/e.m3u8", "s", "source", "https://repo.test", "ok", group="其他频道", status="sample-decoded"),
        ]
        m3u = live.m3u_text(rows, "now").encode()
        txt = live.txt_text(rows).encode()
        docs = [live.row_document(row) for row in rows]
        report = {
            "schema_version": 1, "scan_id": "fixture-scan", "generated_at": "now",
            "candidate_channel_count": len(rows), "probed_channel_count": len(rows),
            "published_channel_count": len(rows), "not_tested_count": 0,
            "selected_source_count": 1, "successful_source_count": 1, "failed_source_count": 0,
            "source_failures": [],
            "playlist_sha256": {"custom-live.m3u": hashlib.sha256(m3u).hexdigest(),
                                "custom-live.txt": hashlib.sha256(txt).hexdigest()},
        }
        m3u_out, txt_out, status_out = reclassify.reclassify(m3u, txt, json.dumps(report).encode())
        m3u_text, txt_text = m3u_out.decode(), txt_out.decode()
        self.assertIn('group-title="央视"', m3u_text)
        self.assertIn('group-title="地方频道"', m3u_text)
        self.assertIn('group-title="其他频道"', m3u_text)
        self.assertIn("1930年代经典电影", txt_text)
        self.assertIn("24 Hour Free Movies", txt_text)
        self.assertEqual(txt_text.count("其他频道,#genre#"), 1)
        updated = json.loads(status_out)
        self.assertEqual(updated["scan_id"], "fixture-scan")
        self.assertEqual(updated["published_channel_count"], len(rows))
        self.assertEqual(updated["classification_version"], 2)
        self.assertNotEqual(updated["playlist_sha256"]["custom-live.m3u"], report["playlist_sha256"]["custom-live.m3u"])

    def test_vod_titles_remain_in_playlist_instead_of_being_filtered(self):
        self.assertEqual(live.classify("10周年纪念特別篇著名演員"), "其他频道")
        self.assertEqual(live.classify("28岁电影"), "其他频道")


if __name__ == "__main__":
    unittest.main()
