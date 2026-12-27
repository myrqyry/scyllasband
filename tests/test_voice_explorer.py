import unittest
import numpy as np
from scyllasband.voice_explorer import measure_audio, contrast_order, variations
from scyllasband.voice_blend import Blend, Mixture, AXES, parent_weights

class ExplorerTest(unittest.TestCase):
    def test_tone_and_silence(self):
        t=np.arange(24000)/24000
        x=.3*np.sin(2*np.pi*180*t)
        m=measure_audio(x,24000)
        self.assertAlmostEqual(m["pitch_hz"],180,delta=3)
        self.assertAlmostEqual(m["centroid_hz"],180,delta=10)
        self.assertGreater(m["voiced_fraction"],.95)
        self.assertIsNone(measure_audio(np.zeros(24000),24000)["pitch_hz"])
        self.assertIsNone(measure_audio(np.zeros(24000),24000)["centroid_hz"])

    def test_contrast_order_keeps_all_and_prioritizes_difference(self):
        def row(p):return dict(pitch_hz=p,centroid_hz=1000,duration_s=2,voiced_fraction=.6)
        rows={"a":row(120),"b":row(121),"c":row(240)}
        order=contrast_order(rows)
        self.assertEqual(set(order),set(rows))
        self.assertEqual(len(order),3)
        self.assertIn("c",order[:2])
        self.assertEqual(order,contrast_order(dict(reversed(list(rows.items())))))

    def test_variations_reproduce_and_bound_every_axis(self):
        b=Mixture("fav",("scylla","gwen","poppy"),(.2,.3,.5),vocoder=(1,0,0))
        rows=variations(b,count=6,seed=17,radius=.2)
        self.assertEqual(rows,variations(b,count=6,seed=17,radius=.2))
        self.assertNotEqual(rows,variations(b,count=6,seed=18,radius=.2))
        for r in rows:
            self.assertEqual(r.parents,b.parents)
            for axis in AXES:
                w=parent_weights(r,axis)
                self.assertAlmostEqual(sum(w),1)
                self.assertLessEqual(sum(abs(a-c) for a,c in zip(w,parent_weights(b,axis))),.4+1e-12)
                self.assertTrue(all(x>=0 for x in w))
        self.assertEqual(parent_weights(variations(Blend("pair","scylla","gwen",.5),count=1,seed=5,radius=0)[0],"identity"),(.5,.5))
