import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import preserve_vod_multi as keep


def subscription_body(repo_names):
    return json.dumps({
        "name": "007",
        "urls": [{"name": name, "url": keep.PAGES_BASE + keep.REPO_DIR + "/" + name}
                 for name in repo_names],
    }).encode("utf-8")


def report_body(repo_count, tier="single"):
    body = {"summary": {"aggregate": {"published_repos": repo_count}}}
    if tier is not None:
        body["tier"] = tier
    return json.dumps(body).encode("utf-8")


class PreserveVodMultiTests(unittest.TestCase):
    def test_nothing_published_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(keep, "fetch", return_value=None):
            self.assertFalse(keep.preserve(Path(tmp)))

    def test_preserves_subscription_report_and_repo_configs(self):
        repo_name = "raw_abc123.json"
        published = {
            keep.SUBSCRIPTION: subscription_body([repo_name]),
            keep.REPORT_JSON: report_body(1),
            keep.REPORT_MD: b"# report",
            keep.REPO_DIR + "/" + repo_name: json.dumps({"sites": [{"name": "A"}]}).encode("utf-8"),
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            site = Path(tmp)
            self.assertTrue(keep.preserve(site))
            self.assertEqual((site / keep.SUBSCRIPTION).read_bytes(), published[keep.SUBSCRIPTION])
            self.assertEqual((site / keep.REPORT_MD).read_bytes(), published[keep.REPORT_MD])
            self.assertEqual(
                (site / keep.REPO_DIR / repo_name).read_bytes(),
                published[keep.REPO_DIR + "/" + repo_name],
            )
            # The entry is published as subscriptions/007.json so the client's
            # default name is 007 even when it ignores the root `name` field.
            self.assertEqual(keep.SUBSCRIPTION, "subscriptions/007.json")

    def test_incomplete_publication_is_rejected(self):
        published = {
            keep.SUBSCRIPTION: subscription_body(["raw_a.json"]),
            keep.REPORT_JSON: report_body(1),
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))

    def test_count_mismatch_is_rejected(self):
        published = {
            keep.SUBSCRIPTION: subscription_body(["raw_a.json"]),
            keep.REPORT_JSON: report_body(2),
            keep.REPORT_MD: b"# report",
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))

    def test_wrong_tier_marker_is_rejected(self):
        published = {
            keep.SUBSCRIPTION: subscription_body(["raw_a.json"]),
            keep.REPORT_JSON: report_body(1, tier="wide"),
            keep.REPORT_MD: b"# report",
            keep.REPO_DIR + "/raw_a.json": json.dumps({"sites": [{"name": "A"}]}).encode("utf-8"),
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))

    def test_missing_repo_config_is_rejected(self):
        published = {
            keep.SUBSCRIPTION: subscription_body(["raw_a.json"]),
            keep.REPORT_JSON: report_body(1),
            keep.REPORT_MD: b"# report",
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))

    def test_unsafe_repo_filename_is_rejected(self):
        published = {
            keep.SUBSCRIPTION: subscription_body(["../../etc/passwd"]),
            keep.REPORT_JSON: report_body(1),
            keep.REPORT_MD: b"# report",
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))

    def test_empty_repo_config_is_rejected(self):
        repo_name = "raw_a.json"
        published = {
            keep.SUBSCRIPTION: subscription_body([repo_name]),
            keep.REPORT_JSON: report_body(1),
            keep.REPORT_MD: b"# report",
            keep.REPO_DIR + "/" + repo_name: json.dumps({"sites": []}).encode("utf-8"),
        }
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))


if __name__ == "__main__":
    unittest.main()
