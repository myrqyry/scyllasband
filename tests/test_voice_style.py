import unittest
import shutil
import tempfile
from pathlib import Path
import numpy as np
from scyllasband.voice_style import VoiceStyle, apply_style, save_style, load_style, STYLE_PRESETS
from scyllasband.voice_studio import PreviewSpec
from scyllasband.studio_preview import clip_key
from scyllasband.voice_blend import Blend
from scyllasband.voice_explorer import measure_audio

class StyleTest(unittest.TestCase):
    def test_neutral_exact_and_validation(self):
        x=np.arange(100,dtype=np.float32)/100
        self.assertEqual(apply_style(x,24000,VoiceStyle()).tobytes(),x.tobytes())
        for kwargs in (dict(energy=4),dict(pitch=float("nan")),dict(air=7),dict(weight=True),dict(tension=0)):
            with self.assertRaises(ValueError):VoiceStyle(**kwargs)
    def test_style_roundtrip_and_cache(self):
        style=STYLE_PRESETS["Soft"]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"style.json"
            save_style(style,p)
            self.assertEqual(load_style(p),style)
            with self.assertRaises(FileExistsError):save_style(style,p)
        b=Blend("test","scylla","gwen",.5)
        self.assertNotEqual(clip_key(PreviewSpec("Hello.","en_us"),b),clip_key(PreviewSpec("Hello.","en_us",style=style),b))
    @unittest.skipUnless(shutil.which('ffmpeg'), 'optional local FFmpeg not installed')
    def test_spectral_shaping(self):
        t=np.arange(24000)/24000
        x=(.1*np.sin(2*np.pi*200*t)+.1*np.sin(2*np.pi*5000*t)).astype(np.float32)
        y=apply_style(x,24000,VoiceStyle(air=6))
        self.assertEqual(y.shape,x.shape)
        self.assertGreater(measure_audio(y,24000)["centroid_hz"],measure_audio(x,24000)["centroid_hz"])
