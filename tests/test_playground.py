"""Scylla Lab's bounded client contract; actual HTTP and synthesis are smoke-tested separately."""
import base64
import io
import unittest
import wave
from unittest.mock import patch

from scyllasband.playground_server import SynthPayload, ConvertPayload, pcm_wav, parse_rvc_wav, get_rvc_models


def sample_wav():
    return pcm_wav([0.0, 0.4, -0.4, 0.0] * 6000, 24000)


class PlaygroundContractTest(unittest.TestCase):
    def test_default_presets_and_bounded_delivery(self):
        payload = SynthPayload(text="Hello from work.", voice="scylla")
        self.assertEqual(payload.quality, "standard")
        self.assertEqual(payload.delivery["energy"], 2.)
        self.assertFalse(payload.expanded)
        for bad in ({"text": " "}, {"text": "a" * 501}, {"text": "Hello", "delivery": {"energy": 7}},
                    {"text": "Hi", "quality": "magic"}, {"text": "Hi", "sampler": "other"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                SynthPayload(**bad)

    def test_language_and_temperature_settings_reach_backend_contract(self):
        options = SynthPayload(text="Hello.", voice="scylla", language="en_us", temperature=0.75)
        self.assertEqual(options.language, "en_us")
        self.assertEqual(options.temperature, 0.75)
        with self.assertRaises(ValueError):
            SynthPayload(text="Hello.", temperature=3.1)

    def test_per_axis_auto_is_not_coerced_to_neutral(self):
        from scyllasband.delivery import delivery_tensors
        fields = {"energy": None, "tension": 2.0, "valence": None, "assertiveness": 2.1}
        value = SynthPayload(text="An intentional pause.", voice="scylla", delivery=fields)
        values, present, resolved = delivery_tensors(value.delivery)
        self.assertIsNone(resolved["energy"])
        self.assertIsNone(resolved["valence"])
        self.assertFalse(bool(present[0, 0]))
        self.assertFalse(bool(present[0, 2]))
        self.assertTrue(bool(present[0, 1]))
        self.assertTrue(bool(present[0, 3]))
        with self.assertRaises(ValueError):
            SynthPayload(text="Bad.", delivery={"energy": None, "tension": None, "valence": None, "assertiveness": None, "mystery": 2.0})

    def test_wav_rejects_unsafe_uploads(self):
        raw = sample_wav()
        self.assertEqual(parse_rvc_wav(raw), raw)
        with self.assertRaises(ValueError):
            parse_rvc_wav(b"not a wav")
        with self.assertRaises(ValueError):
            ConvertPayload(audio_base64="malformed!", model="voice.pth")
        with self.assertRaises(ValueError):
            ConvertPayload(audio_base64=base64.b64encode(raw).decode(), model="../../etc/passwd")

    def test_rvc_model_list_uses_only_operator_offered_entries(self):
        with patch("scyllasband.playground_server.read_rvc_status", return_value={
            "available": True, "models": ["voices/okay.pth", "../../escape.pth", "http://bad.pth", "voices/okay.pth"]
        }):
            self.assertEqual(get_rvc_models(), ["voices/okay.pth"])

    def test_existing_wav_can_be_sent_as_conversion_input(self):
        raw = sample_wav()
        request = ConvertPayload(audio_base64=base64.b64encode(raw).decode(), model="voices/okay.pth", transpose=3)
        self.assertEqual(request.transpose, 3)
        self.assertEqual(parse_rvc_wav(base64.b64decode(request.audio_base64)), raw)
