import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import preserve_custom_live as keep


def make_playlists(m3u_urls, txt_urls, prefix):
    m3u_name, txt_name, status_name = keep.files_for(prefix)
    m3u = "".join(f"#EXTINF:-1,{i}\n{url}\n" for i, url in enumerate(m3u_urls)).encode("utf-8")
    txt = "".join(f"频道{i},{url}\n" for i, url in enumerate(txt_urls)).encode("utf-8")
    status = json.dumps({
        "channel_count": len(m3u_urls),
        "published_channel_count": len(m3u_urls),
        "playlist_sha256": {
            m3u_name: hashlib.sha256(m3u).hexdigest(),
            txt_name: hashlib.sha256(txt).hexdigest(),
        },
    }).encode("utf-8")
    return {m3u_name: m3u, txt_name: txt, status_name: status}


class ValidateTests(unittest.TestCase):
    def test_shared_endpoints_across_channels_are_allowed(self):
        prefix = "daily-live"
        urls = ["https://a.example/one.m3u8", "https://a.example/one.m3u8", "https://b.example/two.m3u8"]
        published = make_playlists(urls, urls, prefix)
        status = keep.validate(
            published[keep.files_for(prefix)[0]],
            published[keep.files_for(prefix)[1]],
            published[keep.files_for(prefix)[2]],
            prefix=prefix,
        )
        self.assertEqual(status["channel_count"], 3)

    def test_duplicate_channel_names_are_allowed(self):
        prefix = "daily-live"
        m3u_urls = ["https://a.example/one.m3u8", "https://b.example/two.m3u8"]
        txt_urls = ["https://b.example/two.m3u8", "https://a.example/one.m3u8"]
        published = make_playlists(m3u_urls, txt_urls, prefix)
        keep.validate(
            published[keep.files_for(prefix)[0]],
            published[keep.files_for(prefix)[1]],
            published[keep.files_for(prefix)[2]],
            prefix=prefix,
        )

    def test_multicast_suffix_is_kept_and_backup_url_is_ignored(self):
        prefix = "my-live"
        primary = "http://host.example/bysid/882,239.106.3.114:49152"
        txt_line = f"频道A,{primary},http://backup.example/b.m3u8"
        m3u = f"#EXTINF:-1,A\n{primary}\n".encode("utf-8")
        txt = (txt_line + "\n").encode("utf-8")
        status = json.dumps({
            "channel_count": 1,
            "playlist_sha256": {
                keep.files_for(prefix)[0]: hashlib.sha256(m3u).hexdigest(),
                keep.files_for(prefix)[1]: hashlib.sha256(txt).hexdigest(),
            },
        }).encode("utf-8")
        keep.validate(m3u, txt, status, prefix=prefix)

    def test_mismatched_endpoint_sets_are_rejected(self):
        prefix = "daily-live"
        published = make_playlists(
            ["https://a.example/one.m3u8"],
            ["https://b.example/other.m3u8"],
            prefix,
        )
        with self.assertRaises(RuntimeError):
            keep.validate(
                published[keep.files_for(prefix)[0]],
                published[keep.files_for(prefix)[1]],
                published[keep.files_for(prefix)[2]],
                prefix=prefix,
            )

    def test_byte_mismatch_is_rejected(self):
        prefix = "my-live"
        published = make_playlists(["https://a.example/one.m3u8"], ["https://a.example/one.m3u8"], prefix)
        m3u_name, txt_name, status_name = keep.files_for(prefix)
        broken = published[m3u_name][:-1] + b"x"
        with self.assertRaises(RuntimeError):
            keep.validate(broken, published[txt_name], published[status_name], prefix=prefix)


if __name__ == "__main__":
    unittest.main()
