import tempfile
import unittest
from pathlib import Path
import numpy as np
from scyllasband.voice_blend import _lerp, _row_quantized, build_bundle, Blend

class VoiceBlendTest(unittest.TestCase):
    def test_float_endpoints_and_midpoint(self):
        a=np.array([[1.,-3.],[0.,7.]],dtype=np.float32)
        b=np.array([[4.,1.],[2.,3.]],dtype=np.float32)
        self.assertEqual(_lerp(a,b,0).tobytes(),a.tobytes())
        self.assertEqual(_lerp(a,b,1).tobytes(),b.tobytes())
        np.testing.assert_array_equal(_lerp(a,b,.5),np.array([[2.5,-1.],[1.,5.]],dtype=np.float32))
    def test_quantized_endpoint_preserves_row_and_scale(self):
        a=np.array([-128,0,127],dtype=np.int8); b=np.array([127,4,-12],dtype=np.int8)
        for weight,expected,s in ((0,a,np.float32(.02)),(1,b,np.float32(.03))):
            row,scale=_row_quantized(a,b,np.float32(.02),np.float32(.03),weight)
            self.assertEqual(row.tobytes(),expected.tobytes())
            self.assertEqual(scale.tobytes(),s.tobytes())
    def test_quantized_midpoint_in_real_space(self):
        a=np.array([-127,17,100,0],dtype=np.int8)
        b=np.array([100,50,-45,25],dtype=np.int8)
        sa,sb=np.float32(.01),np.float32(.03)
        row,scale=_row_quantized(a,b,sa,sb,.35)
        target=.65*a.astype(np.float32)*sa+.35*b.astype(np.float32)*sb
        self.assertTrue(np.all(np.abs(row.astype(np.float32)*scale-target)<=scale/2+1e-6))
    def test_reject_unqualified_source_and_existing_output(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/"source";source.mkdir()
            (source/"manifest.json").write_text("{}")
            out=Path(d)/"result"
            with self.assertRaisesRegex(ValueError,"exact 14-voice"):
                build_bundle(source,out,[Blend("test","scylla","gwen",.5)])
            self.assertFalse(out.exists())
            out.mkdir()
            with self.assertRaisesRegex(ValueError,"nonexistent"):
                build_bundle(source,out,[Blend("test","scylla","gwen",.5)])
