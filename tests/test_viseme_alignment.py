"""Phone-duration -> VRM viseme timing must match the audio from the *same* synthesis."""
import base64
import json
import unittest

from scyllasband.viseme_alignment import encode_viseme_alignment


def unpack(encoded):
    return json.loads(base64.b64decode(encoded))


class AlignedVisemesTest(unittest.TestCase):
    def test_actual_latent_durations_follow_consonants_vowels_and_silence(self):
        chunks = [{"phones": ["<sil>", "m", "a", "ˈ", "ɪ", "u", "o", "<end_stmt>", "<sil>"],
                   "durations": [3, 2, 5, 0, 4, 4, 6, 0, 1]}]
        result = unpack(encode_viseme_alignment(chunks, sample_count=25 * 512))
        self.assertEqual(result["v"], 1)
        self.assertEqual(result["hop"], 512)
        self.assertEqual(result["total"], 25)
        self.assertEqual(result["events"], [
            [5, 0], [10, 1], [14, 2], [18, 3], [24, 5], [25, 0],
        ])

    def test_multichunk_continuity_exact_sample_count(self):
        chunks = [
            {"phones": ["a", "u"], "durations": [12, 14]},
            {"phones": ["m", "i"], "durations": [9, 13]},
        ]
        result = unpack(encode_viseme_alignment(chunks, sample_count=48 * 512))
        self.assertEqual(result["events"], [[12, 1], [26, 3], [35, 0], [48, 4]])

    def test_contract_refuses_misaligned_or_untrusted_metadata(self):
        good = [{"phones": ["a"], "durations": [10]}]
        self.assertIsNone(encode_viseme_alignment(good, sample_count=10 * 512 + 5))
        self.assertIsNone(encode_viseme_alignment(good, sample_count=9 * 512))
        self.assertIsNone(encode_viseme_alignment([{"phones":["a"], "durations":[-1]}], sample_count=512))
        self.assertIsNone(encode_viseme_alignment([{"phones":["a"], "durations":[1, 2]}], sample_count=512))
        self.assertIsNone(encode_viseme_alignment([], sample_count=512))
        self.assertIsNone(encode_viseme_alignment([{"phones":["bogus"], "durations":[1]}], sample_count=512))
