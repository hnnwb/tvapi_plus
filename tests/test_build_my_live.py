import hashlib
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import build_custom_live as live
import build_my_live as mylive


class BuildMyLiveTests(unittest.TestCase):
    def _manifest(self, root: Path, channels: list[dict]) -> Path:
        payload = {"schema_version": 1, "channel_count": len(channels), "channels": channels}
        path = root / "manifest.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def _pool(self, root: Path, rows: list[tuple[str, str]]) -> tuple[Path, Path, Path]:
        channels = [live.Channel(name, url, "s", "src", "", "ok", group="央视", status="sample-decoded")
                    for name, url in rows]
        m3u = root / "decoded.m3u"
        txt = root / "decoded.txt"
        m3u.write_text(live.m3u_text(channels, "now"), encoding="utf-8")
        txt.write_text(live.txt_text(channels), encoding="utf-8")
        daily = root / "daily-status.json"
        daily.write_text(json.dumps({"scan_id": "scan-x", "published_channel_count": len(rows)}), encoding="utf-8")
        return m3u, txt, daily

    def test_refresh_prefers_daily_verified_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self._manifest(root, [{
                "name": "CCTV1综合", "group": "央视",
                "seed_urls": ["https://seed.test/old.m3u8"],
            }])
            m3u, txt, daily = self._pool(root, [("CCTV-1 综合", "https://daily.test/new.m3u8")])
            channels = mylive.load_manifest(manifest)
            pool, fps = mylive.load_pool(m3u, txt, root / "missing.json")
            rows = mylive.refresh(channels, pool, fps, probe_seeds=False, workers=2)
            self.assertEqual(rows[0]["level"], "daily-verified")
            self.assertEqual(rows[0]["url"], "https://daily.test/new.m3u8")

    def test_seed_only_channel_is_kept_and_marked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self._manifest(root, [{
                "name": "南京十八频道", "group": "地方频道",
                "seed_urls": ["https://seed.test/nj18.m3u8"],
            }])
            m3u, txt, daily = self._pool(root, [("CCTV-1 综合", "https://daily.test/new.m3u8")])
            channels = mylive.load_manifest(manifest)
            pool, fps = mylive.load_pool(m3u, txt, root / "missing.json")
            rows = mylive.refresh(channels, pool, fps, probe_seeds=False, workers=2)
            self.assertEqual(rows[0]["level"], "seed-only")
            self.assertEqual(rows[0]["url"], "https://seed.test/nj18.m3u8")

    def test_outputs_have_matching_hashes_and_fixed_channel_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self._manifest(root, [
                {"name": "CCTV1综合", "group": "央视", "seed_urls": ["https://seed.test/old.m3u8"]},
                {"name": "南京十八频道", "group": "地方频道", "seed_urls": ["https://seed.test/nj18.m3u8"]},
            ])
            m3u, txt, daily = self._pool(root, [("CCTV-1 综合", "https://daily.test/new.m3u8")])
            channels = mylive.load_manifest(manifest)
            pool, fps = mylive.load_pool(m3u, txt, root / "missing.json")
            rows = mylive.refresh(channels, pool, fps, probe_seeds=False, workers=2)
            out = root / "out"
            status = mylive.write_outputs(rows, out, "scan-x", probe_seeds=False)
            self.assertEqual(status["scan_id"], "scan-x")
            self.assertEqual(status["channel_count"], 2)
            self.assertEqual(status["playlist_sha256"]["my-live.m3u"],
                             hashlib.sha256((out / "my-live.m3u").read_bytes()).hexdigest())
            self.assertEqual(status["playlist_sha256"]["my-live.txt"],
                             hashlib.sha256((out / "my-live.txt").read_bytes()).hexdigest())
            txt_text = (out / "my-live.txt").read_text(encoding="utf-8")
            self.assertIn("央视,#genre#", txt_text)
            self.assertIn("地方频道,#genre#", txt_text)
            # both channels appear exactly once in the published TXT
            self.assertEqual(txt_text.count("https://daily.test/new.m3u8"), 1)
            self.assertEqual(txt_text.count("https://seed.test/nj18.m3u8"), 1)

    def test_bad_token_url_is_dropped_from_seed_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self._manifest(root, [{
                "name": "测试频道", "group": "央视",
                "seed_urls": ["https://seed.test/live.m3u8?token=secret"],
            }])
            channels = mylive.load_manifest(manifest)
            self.assertEqual(channels[0]["seed_urls"], [])

    def test_match_key_normalizes_cctv_and_traditional(self):
        self.assertEqual(mylive.match_key("CCTV-1 综合"), "id:cctv1")
        self.assertEqual(mylive.match_key("cctv1"), "id:cctv1")
        self.assertEqual(mylive.match_key("江蘇衛視"), mylive.match_key("江苏卫视"))


if __name__ == "__main__":
    unittest.main()
