"""Canonical IPA phoneme stream, OVR-15/VRM-6 projections, and header transport contract."""
import base64
import json
import unittest

from scyllasband.viseme_alignment import (
    LATENT_HOP,
    OVR15_NAMES,
    SAMPLE_RATE,
    VRM6_NAMES,
    _CONSONANTS,
    _VOWELS,
    build_speech_sidecar,
    encode_viseme_alignment,
    extract_timed_phonemes,
    project_to_ovr15,
    project_to_vrm6,
)


def unpack(encoded):
    return json.loads(base64.b64decode(encoded))


class AlignedVisemesTest(unittest.TestCase):
    def test_actual_latent_durations_follow_consonants_vowels_and_silence(self):
        chunks = [{
            "phones": ["<sil>", "m", "a", "ˈ", "ɪ", "u", "o", "<end_stmt>", "<sil>"],
            "durations": [3, 2, 5, 0, 4, 4, 6, 0, 1],
        }]
        result = unpack(encode_viseme_alignment(chunks, sample_count=25 * LATENT_HOP))
        self.assertEqual(result["v"], 1)
        self.assertEqual(result["hop"], LATENT_HOP)
        self.assertEqual(result["total"], 25)
        self.assertEqual(result["events"], [
            [5, 0], [10, 1], [14, 2], [18, 3], [24, 5], [25, 0],
        ])

    def test_consonants_preserved_in_ipa_stream_and_projected_to_ovr15_and_vrm6(self):
        phones = ["p", "f", "θ", "d", "k", "ʃ", "s", "n", "ɹ", "a", "ɛ", "i", "o", "u", "<sil>"]
        durations = [2] * len(phones)
        total_frames = sum(durations)
        chunks = [{"phones": phones, "durations": durations, "word_starts": [5, 10]}]

        sidecar = build_speech_sidecar(
            chunks, sample_count=total_frames * LATENT_HOP, language="en_us", viseme_set="ovr15"
        )
        self.assertIsNotNone(sidecar)
        self.assertEqual(sidecar["language"], "en_us")
        self.assertEqual(sidecar["timingSource"], "tts_durations")
        self.assertEqual(sidecar["phonemeSet"], "ipa-v1")
        self.assertEqual(sidecar["visemeSet"], "ovr15")

        # Every non-zero-duration phone (including consonants) is preserved verbatim.
        self.assertEqual([p["sym"] for p in sidecar["phonemes"]], phones)
        # Strict monotonicity and exact ms derivation from hop=512 @ 24 kHz.
        prev_end = 0.0
        for idx, entry in enumerate(sidecar["phonemes"]):
            self.assertLess(entry["startMs"], entry["endMs"])
            self.assertEqual(entry["startMs"], prev_end)
            prev_end = entry["endMs"]
            expected_end = round((idx + 1) * 2 * LATENT_HOP * 1000.0 / SAMPLE_RATE, 3)
            self.assertEqual(entry["endMs"], expected_end)

        # Words are emitted when word_starts exist.
        self.assertEqual(len(sidecar["words"]), 3)
        for word in sidecar["words"]:
            self.assertLess(word["startMs"], word["endMs"])

        # OVR-15 maps every consonant group accurately without collapsing to sil.
        expected_ovr15 = [
            "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR",
            "aa", "E", "I", "O", "U", "sil",
        ]
        self.assertEqual([v["viseme"] for v in sidecar["visemes"]], expected_ovr15)
        for v in sidecar["visemes"]:
            self.assertIn(v["viseme"], OVR15_NAMES)
            self.assertLess(v["startMs"], v["endMs"])

        # Edge projection to VRM-6 collapses consonants to neutral only at the edge.
        vrm6 = project_to_vrm6(sidecar["phonemes"])
        for v in vrm6:
            self.assertIn(v["viseme"], VRM6_NAMES)
            self.assertLess(v["startMs"], v["endMs"])
        self.assertEqual(
            [v["viseme"] for v in vrm6],
            ["neutral", "aa", "ih", "ee", "oh", "ou", "neutral"],
        )

    def test_every_vocab_consonant_and_vowel_projects_cleanly(self):
        all_phones = sorted(_CONSONANTS | set(_VOWELS))
        chunks = [{"phones": all_phones, "durations": [1] * len(all_phones)}]
        extracted = extract_timed_phonemes(chunks, sample_count=len(all_phones) * LATENT_HOP)
        self.assertIsNotNone(extracted)
        phonemes, words = extracted
        self.assertEqual(words, [])
        self.assertEqual(len(phonemes), len(all_phones))
        ovr = project_to_ovr15(phonemes)
        vrm = project_to_vrm6(phonemes)
        self.assertTrue(all(v["viseme"] in OVR15_NAMES and v["viseme"] != "sil" for v in ovr))
        self.assertTrue(all(v["viseme"] in VRM6_NAMES for v in vrm))

    def test_multichunk_continuity_exact_sample_count(self):
        chunks = [
            {"phones": ["a", "u"], "durations": [12, 14]},
            {"phones": ["m", "i"], "durations": [9, 13]},
        ]
        result = unpack(encode_viseme_alignment(chunks, sample_count=48 * LATENT_HOP))
        self.assertEqual(result["events"], [[12, 1], [26, 3], [35, 0], [48, 4]])

        sidecar = build_speech_sidecar(chunks, sample_count=48 * LATENT_HOP, viseme_set="vrm6")
        self.assertEqual(sidecar["visemeSet"], "vrm6")
        self.assertEqual([p["sym"] for p in sidecar["phonemes"]], ["a", "u", "m", "i"])
        self.assertEqual([v["viseme"] for v in sidecar["visemes"]], ["aa", "ou", "neutral", "ee"])

    def test_contract_refuses_misaligned_or_untrusted_metadata(self):
        good = [{"phones": ["a"], "durations": [10]}]
        self.assertIsNone(encode_viseme_alignment(good, sample_count=10 * LATENT_HOP + 5))
        self.assertIsNone(encode_viseme_alignment(good, sample_count=9 * LATENT_HOP))
        self.assertIsNone(build_speech_sidecar(good, sample_count=9 * LATENT_HOP))
        self.assertIsNone(encode_viseme_alignment([{"phones": ["a"], "durations": [-1]}], sample_count=LATENT_HOP))
        self.assertIsNone(encode_viseme_alignment([{"phones": ["a"], "durations": [1, 2]}], sample_count=LATENT_HOP))
        self.assertIsNone(encode_viseme_alignment([], sample_count=LATENT_HOP))
        self.assertIsNone(encode_viseme_alignment([{"phones": ["bogus"], "durations": [1]}], sample_count=LATENT_HOP))
        with self.assertRaises(ValueError):
            build_speech_sidecar(good, sample_count=10 * LATENT_HOP, viseme_set="invalid")

    def test_zero_frame_nonverbal_event_marks_are_accepted(self):
        chunks = [
            {
                "phones": ["<sil>", "h", "ə", "l", "o", "ʊ", "<nonverbal>", "<pause_comma>", "<sil>", "<nv>", "ɑ", "<nv_long>", "<end_stmt>", "<sil>"],
                "durations": [2, 2, 3, 2, 2, 2, 0, 0, 3, 0, 4, 0, 0, 2],
                "word_starts": [1, 9],
            }
        ]
        sample_count = sum(chunks[0]["durations"]) * LATENT_HOP
        sidecar = build_speech_sidecar(chunks, sample_count=sample_count)
        self.assertIsNotNone(sidecar)
        self.assertNotIn("<nonverbal>", [p["sym"] for p in sidecar["phonemes"]])
        self.assertNotIn("<nv>", [p["sym"] for p in sidecar["phonemes"]])
        self.assertIsNotNone(encode_viseme_alignment(chunks, sample_count=sample_count))
        self.assertIsNone(
            build_speech_sidecar(
                [{"phones": ["a", "<nonverbal>"], "durations": [2, 1]}],
                sample_count=3 * LATENT_HOP,
            )
        )
