"""Native metadata exports retain the generated sample timeline."""
import unittest

from scyllasband.alignment_export import export_alignment


def fixture():
    return {"sample_count": 4450, "chunks": [
        {"sample_start": 0, "speech_sample_start": 0, "sample_end": 2048, "pause_samples": 0,
         "phones": ["<sil>", "h", "a", "ː", "<sil>"], "durations": [1, 1, 1, 0, 1],
         "alignment": {"version": 1, "hop": 512,
                       "phones": [[0,512],[512,1024],[1024,1536],[1536,1536],[1536,2048]],
                       "words": [{"phone_start": 1, "phone_end": 4, "sample_start": 512, "sample_end": 1536,
                                  "record_index": 0, "sentence_id": "chunk_0001", "text": "Hi."}]}},
        {"sample_start": 2048, "speech_sample_start": 2402, "sample_end": 4450, "pause_samples": 354,
         "phones": ["<sil>", "b", "a", "<sil>"], "durations": [1,1,1,1],
         "alignment": {"version": 1, "hop": 512,
                       "phones": [[2402,2914],[2914,3426],[3426,3938],[3938,4450]],
                       "words": [{"phone_start": 1, "phone_end": 3, "sample_start": 2914, "sample_end": 3938,
                                  "record_index": 1, "sentence_id": "chunk_0002", "text": "Bye."}]}}
    ]}


class AlignmentExportTest(unittest.TestCase):
    def test_srt_sample_clock_with_nonframe_pause(self):
        self.assertEqual(export_alignment(fixture(), 24000, format="srt", level="word"),
                         "1\n00:00:00,021 --> 00:00:00,064\nHi.\n\n2\n00:00:00,121 --> 00:00:00,164\nBye.\n")

    def test_vtt_uses_absolute_clock_and_escapes_labels(self):
        data=fixture()
        data["chunks"][1]["alignment"]["words"][0]["text"]="A & B <x>"
        result=export_alignment(data,24000,format="vtt",level="word")
        self.assertTrue(result.startswith("WEBVTT\n\n"))
        self.assertIn("00:00:00.121 --> 00:00:00.164\nA &amp; B &lt;x&gt;",result)

    def test_audacity_preserves_phone_intervals_and_omits_zero_length_controls(self):
        result=export_alignment(fixture(),24000,format="audacity",level="phone")
        rows=result.splitlines()
        self.assertEqual(len(rows),8)
        self.assertEqual(rows[0],"0.000000000\t0.021333333\t<sil>")
        self.assertEqual(rows[4],"0.100083333\t0.121416667\t<sil>")
        self.assertNotIn("ː",result)

    def test_unlabelled_words_refuse_text_export_but_phone_export_available(self):
        data=fixture()
        data["chunks"][0]["alignment"]["words"][0]["text"]=None
        for level in ("word","sentence"):
            with self.assertRaisesRegex(ValueError,"unlabelled"):
                export_alignment(data,24000,format="srt",level=level)
        self.assertIn("h",export_alignment(data,24000,format="audacity",level="phone"))

    def test_sentence_across_targets_joins_labels_and_keeps_span(self):
        data=fixture()
        w=data["chunks"][1]["alignment"]["words"][0]
        w["record_index"]=0;w["sentence_id"]="chunk_0001"
        self.assertEqual(export_alignment(data,24000,format="srt",level="sentence"),
                         "1\n00:00:00,021 --> 00:00:00,164\nHi. Bye.\n")

    def test_inconsistent_sample_or_phone_metadata_rejected(self):
        for mutate in (
            lambda x:x.update(sample_count=4449),
            lambda x:x["chunks"][0]["alignment"]["phones"][1].__setitem__(1,1025),
            lambda x:x["chunks"][1].update(pause_samples=353),
            lambda x:x["chunks"][0]["alignment"]["words"][0].update(sample_end=1537),
            lambda x:x["chunks"][0]["durations"].__setitem__(0,True),
        ):
            data=fixture();mutate(data)
            with self.assertRaises(ValueError):
                export_alignment(data,24000,format="srt",level="word")


if __name__=="__main__":
    unittest.main()
