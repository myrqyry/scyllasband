import json
import shutil
import tempfile
import unittest
from pathlib import Path
import numpy as np
from scyllasband.voice_style import VoiceStyle, STYLE_PRESETS, save_style, load_style, apply_style, render_expression

class StyleTest(unittest.TestCase):
    def test_defaults_and_bounds(self):
        self.assertEqual(VoiceStyle().delivery(), {})
        self.assertEqual(VoiceStyle(intensity=0).delivery(), {"intensity": 0})
        for fields in (dict(intensity=True), dict(pace=float("nan")), dict(pitch=3), dict(air=7)):
            with self.assertRaises(ValueError):
                VoiceStyle(**fields)
        with self.assertRaisesRegex(ValueError, "pitch"):
            VoiceStyle(pitch=1.5).delivery({"pitch": [-1, 1]})

    def test_roundtrip_and_legacy_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "style.json"
            save_style(STYLE_PRESETS["Soft"], p)
            self.assertEqual(load_style(p), STYLE_PRESETS["Soft"])
            with self.assertRaises(FileExistsError):
                save_style(VoiceStyle(), p)
            p.write_text(json.dumps({"schema": 1, "style": {"energy": 2}}))
            with self.assertRaisesRegex(ValueError, "v2"):
                load_style(p)

    def test_neutral_preserves_pcm(self):
        x = np.arange(100, dtype=np.float32) / 100
        self.assertEqual(apply_style(x, 24000, VoiceStyle()).tobytes(), x.tobytes())

    @unittest.skipUnless(shutil.which("ffmpeg"), "optional local FFmpeg unavailable")
    def test_air_eq_preserves_sample_count_and_increases_high_frequency_energy(self):
        t = np.arange(24000) / 24000
        x = (.1*np.sin(2*np.pi*200*t)+.1*np.sin(2*np.pi*5000*t)).astype(np.float32)
        y = apply_style(x, 24000, VoiceStyle(air=6))
        self.assertEqual(y.shape, x.shape)
        def ratio(z):
            bins = abs(np.fft.rfft(z))
            return bins[5000] / bins[200]
        self.assertGreater(ratio(y), ratio(x))

if __name__ == "__main__":
    unittest.main()
