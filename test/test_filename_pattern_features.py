import sys
import os
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock

# Ensure we can import instaloader
sys.path.insert(0, os.getcwd())

from instaloader.instaloader import Instaloader, _ArbitraryItemFormatter, PostSidecarNode, Post
from instaloader.structures import PostSidecarNode as StructPostSidecarNode

class TestNewFeatures(unittest.TestCase):
    def test_timezone_formatting(self):
        # Mock object with date_utc
        class MockItem:
            date_utc = datetime(2023, 1, 1, 12, 0, 0)
            date_local = datetime(2023, 1, 1, 12, 0, 0)
            date = date_utc
            
        item = MockItem()
        formatter = _ArbitraryItemFormatter(item)
        
        # Test {date} (default UTC)
        self.assertEqual(formatter.format("{date:%H}"), "12")
        
        # Test {date+5} (UTC + 5 hours) -> 17:00
        self.assertEqual(formatter.format("{date+5:%H}"), "17")
        
        # Test {date-5} (UTC - 5 hours) -> 07:00
        self.assertEqual(formatter.format("{date-5:%H}"), "07")
        
        # Test {date_utc+1}
        self.assertEqual(formatter.format("{date_utc+1:%H}"), "13")

    def test_fileId_placeholder(self):
        # Mock Post
        post = MagicMock(spec=Post)
        post_formatter = _ArbitraryItemFormatter(post)
        
        # Post should return literal {fileId}
        self.assertEqual(post_formatter.format("test_{fileId}"), "test_{fileId}")
        
        # Mock SidecarNode
        # Note: PostSidecarNode is a NamedTuple, so we can't MagicMock it easily to act like one.
        # We use the actual class.
        node = StructPostSidecarNode(is_video=False, display_url="url", video_url=None, id="12345")
        node_formatter = _ArbitraryItemFormatter(node)
        
        # SidecarNode should return id
        # Wait, my logic in get_value for PostSidecarNode returns self._item.id
        # But _ArbitraryItemFormatter logic:
        # if key == 'fileId' and isinstance(self._item, PostSidecarNode): return self._item.id
        self.assertEqual(node_formatter.format("{fileId}"), "12345")

    def test_sidecar_node_structure(self):
        # Verify PostSidecarNode has id field
        node = StructPostSidecarNode(is_video=False, display_url="url", video_url=None, id="test_id")
        self.assertEqual(node.id, "test_id")

    def test_fallback_syntax(self):
        # Test {fileId|mediaid} for Post - should preserve literal for later replacement
        post = MagicMock(spec=Post)
        post.mediaid = 123456789
        post_formatter = _ArbitraryItemFormatter(post)
        self.assertEqual(post_formatter.format("{fileId|mediaid}"), "{fileId|mediaid}")

        # Test {fileId|mediaid} for SidecarNode (fileId available, should use fileId)
        node = StructPostSidecarNode(is_video=False, display_url="url", video_url=None, id="99999")
        node_formatter = _ArbitraryItemFormatter(node)
        self.assertEqual(node_formatter.format("{fileId|mediaid}"), "99999")

        # Test multi-level fallback {a|b|c} for non-fileId cases
        class MockItem:
            c = "fallback_c"
        item = MockItem()
        formatter = _ArbitraryItemFormatter(item)
        self.assertEqual(formatter.format("{a|b|c}"), "fallback_c")

        # Test all fallbacks invalid - returns literal
        self.assertEqual(formatter.format("{x|y|z}"), "{x|y|z}")

    def test_target_base_placeholder(self):
        # Test target_base with tagged posts path
        class MockItem:
            pass
        item = MockItem()
        formatter = _ArbitraryItemFormatter(item)

        # Test username/:tagged -> username
        self.assertEqual(formatter.format("{target_base}", target="mm.91_/:tagged"), "mm.91_")

        # Test hashtag with # prefix
        self.assertEqual(formatter.format("{target_base}", target="#hashtag"), "hashtag")

        # Test feed with : prefix
        self.assertEqual(formatter.format("{target_base}", target=":feed"), "feed")

        # Test location with % prefix
        self.assertEqual(formatter.format("{target_base}", target="%12345"), "12345")

        # Test plain username
        self.assertEqual(formatter.format("{target_base}", target="username"), "username")

        # Test with Path object
        from pathlib import Path
        self.assertEqual(formatter.format("{target_base}", target=Path("mm.91_") / ":tagged"), "mm.91_")

    def test_normalize_post_data_preserves_carousel_item_id(self):
        normalized = Post._normalize_post_data({
            "media_type": 8,
            "code": "ABC123",
            "pk": "900001",
            "taken_at": 1700000000,
            "user": {"pk": "42", "username": "alice"},
            "carousel_media": [
                {
                    "media_type": 1,
                    "pk": 900010,
                    "id": "900010_42",
                    "code": "ITEM1",
                    "image_versions2": {"candidates": [{"url": "https://example.com/1.jpg"}]},
                },
                {
                    "media_type": 1,
                    "id": "900020",
                    "code": "ITEM2",
                    "image_versions2": {"candidates": [{"url": "https://example.com/2.jpg"}]},
                },
            ],
        })
        edges = normalized["edge_sidecar_to_children"]["edges"]
        self.assertEqual(edges[0]["node"]["id"], "900010")
        self.assertEqual(edges[1]["node"]["id"], "900020")

    def test_download_post_sidecar_fileId_fallback(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            loader = Instaloader(
                sleep=False,
                quiet=True,
                save_metadata=False,
                post_metadata_txt_pattern="",
                filename_pattern="{fileId|mediaid}_{owner_id}",
                dirname_pattern=os.path.join(tmpdir, "{target}"),
                iphone_support=False,
            )
            post = MagicMock(spec=Post)
            post.typename = "GraphSidecar"
            post.is_video = False
            post.mediacount = 2
            post.mediaid = 777777
            post.owner_id = 5651211725
            post.url = "https://example.com/cover.jpg"
            post.date_local = datetime(2026, 11, 28, 14, 23, 57)
            post.get_is_videos.return_value = [False, False]
            post.get_sidecar_nodes.return_value = [
                StructPostSidecarNode(is_video=False, display_url="https://example.com/1.jpg", video_url=None, id="888881"),
                StructPostSidecarNode(is_video=False, display_url="https://example.com/2.jpg", video_url=None, id=None),
            ]

            recorded = []
            loader.download_pic = lambda filename, url, mtime, filename_suffix=None, _attempt=1: (
                recorded.append((filename, filename_suffix)) or True
            )
            try:
                loader.download_post(post, target="yutong0920")
            finally:
                loader.close()

            expected_dir = os.path.join(tmpdir, "yutong0920")
            self.assertEqual(
                recorded,
                [
                    (os.path.join(expected_dir, "888881_5651211725"), None),
                    (os.path.join(expected_dir, "777777_5651211725"), "2"),
                ],
            )

if __name__ == '__main__':
    unittest.main()
