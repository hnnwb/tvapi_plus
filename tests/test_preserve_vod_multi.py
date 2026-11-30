import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import preserve_vod_multi as keep


def subscription_body(repo_names):
    return json.dumps({
        "urls": [{"name": name, "url": keep.PAGES_BASE + keep.REPO_DIR + "/" + name}
                 for name in repo_names]
    }).encode("utf-8")


def report_body(repo_count, tier=None):
    body = {"summary": {"aggregate": {"published_repos": repo_count}}}
    if tier is not None:
        body["tier"] = tier
    return json.dumps(body).encode("utf-8")


def wide_subscription_body(repo_names):
    return json.dumps({
        "urls": [{"name": name, "url": keep.PAGES_BASE + keep.WIDE_REPO_DIR + "/" + name}
                 for name in repo_names]
    }).encode("utf-8")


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


class PreserveBothTiersTests(unittest.TestCase):
    def _strict_bundle(self, repo_name="raw_a.json"):
        return {
            keep.SUBSCRIPTION: subscription_body([repo_name]),
            keep.REPORT_JSON: report_body(1),
            keep.REPORT_MD: b"# strict",
            keep.REPO_DIR + "/" + repo_name: json.dumps({"sites": [{"name": "S"}]}).encode("utf-8"),
        }

    def test_preserves_both_tiers_without_cross_overwriting(self):
        strict_name = "raw_same.json"
        wide_name = "raw_same.json"
        published = self._strict_bundle(strict_name)
        published.update({
            keep.WIDE_SUBSCRIPTION: wide_subscription_body([wide_name]),
            keep.WIDE_REPORT_JSON: report_body(1, tier="wide"),
            keep.WIDE_REPORT_MD: b"# wide",
            keep.WIDE_REPO_DIR + "/" + wide_name: json.dumps({"sites": [{"name": "W"}]}).encode("utf-8"),
        })
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            site = Path(tmp)
            self.assertTrue(keep.preserve(site))
            self.assertEqual(
                (site / keep.REPO_DIR / strict_name).read_bytes(),
                published[keep.REPO_DIR + "/" + strict_name])
            self.assertEqual(
                (site / keep.WIDE_REPO_DIR / wide_name).read_bytes(),
                published[keep.WIDE_REPO_DIR + "/" + wide_name])
            self.assertEqual(
                (site / keep.SUBSCRIPTION).read_bytes(), published[keep.SUBSCRIPTION])
            self.assertEqual(
                (site / keep.WIDE_SUBSCRIPTION).read_bytes(), published[keep.WIDE_SUBSCRIPTION])

    def test_missing_wide_tier_is_skipped(self):
        published = self._strict_bundle()
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            site = Path(tmp)
            self.assertTrue(keep.preserve(site))
            self.assertFalse((site / keep.WIDE_SUBSCRIPTION).exists())

    def test_incomplete_wide_tier_is_rejected(self):
        published = self._strict_bundle()
        published.update({
            keep.WIDE_SUBSCRIPTION: wide_subscription_body(["raw_w.json"]),
            keep.WIDE_REPORT_JSON: report_body(1, tier="wide"),
        })
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))

    def test_wrong_wide_tier_marker_is_rejected(self):
        published = self._strict_bundle()
        published.update({
            keep.WIDE_SUBSCRIPTION: wide_subscription_body(["raw_w.json"]),
            keep.WIDE_REPORT_JSON: report_body(1, tier="strict"),
            keep.WIDE_REPORT_MD: b"# wide",
            keep.WIDE_REPO_DIR + "/raw_w.json": json.dumps({"sites": [{"name": "W"}]}).encode("utf-8"),
        })
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(keep, "fetch", side_effect=lambda name: published.get(name)):
            with self.assertRaises(RuntimeError):
                keep.preserve(Path(tmp))


if __name__ == "__main__":
    unittest.main()
