import unittest
from scyllasband.studio_preview import ClipCache, LatestPreview, clip_key
from scyllasband.voice_studio import PreviewSpec
from scyllasband.voice_blend import Blend

class StudioPreviewTest(unittest.TestCase):
    def test_cache_is_bounded_and_returns_owned_bytes(self):
        c=ClipCache(max_bytes=8,max_entries=2)
        c.put("a",bytearray(b"1234"));c.put("b",b"5678")
        self.assertEqual(c.get("a"),b"1234")
        c.put("c",b"aaaa")
        self.assertIsNone(c.get("b"))
        self.assertEqual(c.get("a"),b"1234")
        c.put("too-large",b"123456789")
        self.assertIsNone(c.get("too-large"))
        self.assertLessEqual(c.size_bytes,8)
        c.put("a",b"xy")
        self.assertEqual(c.size_bytes,6)

    def test_parent_key_independent_of_pair_and_ratio(self):
        spec=PreviewSpec("Hello.","en_us")
        self.assertEqual(clip_key(spec,Blend("a","scylla","gwen",0)),
                         clip_key(spec,Blend("b","poppy","scylla",1)))
        self.assertNotEqual(clip_key(spec,Blend("a","scylla","gwen",0)),
                            clip_key(PreviewSpec("Hello.","en_us",seed=7),Blend("a","scylla","gwen",0)))
        self.assertNotEqual(clip_key(spec,Blend("a","scylla","gwen",.4)),
                            clip_key(spec,Blend("a","scylla","gwen",.4,prosody=.2)))

    def test_latest_only_never_queues_obsolete_requests(self):
        q=LatestPreview()
        a=q.offer("a")
        self.assertEqual(q.take(),(a,"a"))
        q.offer("b");c=q.offer("c")
        self.assertIsNone(q.take())
        self.assertFalse(q.finish(a))
        self.assertEqual(q.take(),(c,"c"))
        self.assertTrue(q.finish(c))
        self.assertIsNone(q.take())

    def test_invalidation_discards_pending_and_active_result(self):
        q=LatestPreview()
        a=q.offer("a");q.take()
        q.offer("b");q.invalidate()
        self.assertFalse(q.finish(a))
        self.assertIsNone(q.take())
