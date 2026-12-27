import tempfile
import unittest
from pathlib import Path
import numpy as np
from scyllasband.voice_blend import Blend, Mixture, mix_rows, mix_quantized, validate_parents, build_bundle

class BlendTest(unittest.TestCase):
    def test_convex_and_exact_endpoint(self):
        rows = np.array([[1,2],[3,4],[5,6]], np.float32)
        np.testing.assert_array_equal(mix_rows(rows, (.25,.25,.5)), [3.5,4.5])
        self.assertEqual(mix_rows(rows,(0,1,0)).tobytes(), rows[1].tobytes())
        q = np.array([[-128,3],[4,5],[6,7]],np.int8)
        scale = np.array([.1,.2,.3],np.float32)
        r,s = mix_quantized(q,scale,(1,0,0))
        self.assertEqual(r.tobytes(),q[0].tobytes())
        self.assertEqual(s.tobytes(),scale[0].tobytes())
        r,s = mix_quantized(q,scale,(.25,.25,.5))
        self.assertTrue(np.all(abs(r.astype(float)*s - np.sum(q.astype(float)*scale[:,None]*np.array([.25,.25,.5])[:,None],axis=0)) <= s/2+1e-6))

    def test_invalid_recipes_and_unqualified_bundle(self):
        for w in ((.2,.2,.2),(-.1,.4,.7),(True,0,0),(float("nan"),0,1)):
            with self.assertRaises(ValueError):
                validate_parents(Mixture("bad",("scylla","gwen","poppy"),w))
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"src";src.mkdir()
            (src/"manifest.json").write_text("{}")
            dst=Path(tmp)/"out"
            with self.assertRaisesRegex(ValueError,"v4"):
                build_bundle(src,dst,[Blend("test","scylla","gwen",.5)])
            self.assertFalse(dst.exists())

class RecipeTest(unittest.TestCase):
    def test_portable_recipe_and_discovery(self):
        from scyllasband.voice_studio import DesignBook, discover_voices
        book = DesignBook([Blend("pair", "scylla", "gwen", .5),
                           Mixture("trio", ("scylla", "gwen", "poppy"), (.2,.3,.5), vocoder=(1,0,0))])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recipes.json"
            book.save(path)
            self.assertEqual(DesignBook.load(path).blends, book.blends)
            with self.assertRaises(FileExistsError):
                book.save(path)
        voices = {name: {"languages":["en_us"]} for name in ("scylla","gwen","poppy","max")}
        a = discover_voices(voices,"en_us",count=4,parent_count=3,seed=5)
        self.assertEqual(a, discover_voices(voices,"en_us",count=4,parent_count=3,seed=5))
        self.assertNotEqual(a, discover_voices(voices,"en_us",count=4,parent_count=3,seed=6))
        self.assertTrue(all(abs(sum(b.weights)-1)<1e-12 for b in a))
        with self.assertRaises(ValueError):
            DesignBook([book.blends[0],book.blends[0]])
