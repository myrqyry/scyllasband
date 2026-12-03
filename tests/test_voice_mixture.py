import unittest
import tempfile
from pathlib import Path
import numpy as np
from scyllasband.voice_blend import Blend, Mixture, mix_rows, mix_quantized, parent_weights, VOICES
from scyllasband.voice_studio import DesignBook, discover_voices, PreviewSpec
from scyllasband.studio_preview import clip_key

class MixtureTest(unittest.TestCase):
    def test_convex_rows_and_exact_endpoint(self):
        rows=np.array([[1,2],[3,4],[5,6]],np.float32)
        np.testing.assert_array_equal(mix_rows(rows,(.25,.25,.5)),[3.5,4.5])
        self.assertEqual(mix_rows(rows,(0,1,0)).tobytes(),rows[1].tobytes())
        quant=np.array([[-128,3],[4,5],[6,7]],np.int8)
        scales=np.array([.1,.2,.3],np.float32)
        r,s=mix_quantized(quant,scales,(1,0,0))
        self.assertEqual(r.tobytes(),quant[0].tobytes())
        self.assertEqual(s.tobytes(),scales[0].tobytes())

    def test_validation_and_recipe_roundtrip(self):
        b=Mixture("trio",("scylla","gwen","poppy"),(.2,.3,.5),vocoder=(1,0,0))
        self.assertEqual(parent_weights(b,"identity"),(.2,.3,.5))
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"recipe.json"
            book=DesignBook([Blend("old","scylla","gwen",.5),b]);book.save(p)
            self.assertEqual(DesignBook.load(p).blends,book.blends)
        for w in ((.2,.2,.2),(-.1,.4,.7),(True,0,0),(float("nan"),0,1),(1,0)):
            with self.assertRaises(ValueError):DesignBook([Mixture("bad",b.parents,w)])
        with self.assertRaises(ValueError):DesignBook([Mixture("bad",("scylla","scylla","poppy"),(.2,.3,.5))])

    def test_discovery_seed_locale_and_bounds(self):
        voices={v:{"languages":["en_us"] if v!="ink" else ["en_gb"]} for v in VOICES}
        a=discover_voices(voices,"en_us",count=6,parent_count=3,seed=7,alpha=1)
        self.assertEqual(a,discover_voices(voices,"en_us",count=6,parent_count=3,seed=7,alpha=1))
        self.assertNotEqual(a,discover_voices(voices,"en_us",count=6,parent_count=3,seed=8,alpha=1))
        self.assertEqual(len({b.name for b in a}),6)
        for b in a:
            self.assertEqual(len(set(b.parents)),3)
            self.assertNotIn("ink",b.parents)
            self.assertAlmostEqual(sum(b.weights),1)
            self.assertTrue(all(x>=0 for x in b.weights))

    def test_cache_endpoint_alias_and_independent_axes(self):
        spec=PreviewSpec("Hello.","en_us")
        p=("scylla","gwen","poppy")
        self.assertEqual(clip_key(spec,Mixture("trio",p,(0,1,0))),clip_key(spec,Blend("old","scylla","gwen",1)))
        self.assertNotEqual(clip_key(spec,Mixture("trio",p,(.2,.3,.5))),clip_key(spec,Mixture("trio",p,(.2,.3,.5),prosody=(1,0,0))))
