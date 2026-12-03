import tempfile
import unittest
from pathlib import Path
from scyllasband.voice_blend import Blend, Mixture, VOICES
from scyllasband.voice_preferences import PreferenceProfile, guided_discovery, design_key, preference_score

class PreferenceTest(unittest.TestCase):
    def setUp(self):
        self.voices={v:{"languages":["en_us"] if v!="ink" else ["en_gb"]} for v in VOICES}
        self.a=Blend("silk","scylla","gwen",.4)
        self.b=Blend("other","felix","poppy",.7)
    def test_feedback_roundtrip_replacement_and_clear(self):
        p=PreferenceProfile()
        p.rate(self.a,"en_us",1)
        alias=Blend("alias","scylla","gwen",.4)
        self.assertEqual(p.rating(alias,"en_us"),1)
        p.rate(alias,"en_us",-1)
        self.assertEqual(len(p.entries),1)
        self.assertEqual(p.rating(self.a,"en_us"),-1)
        self.assertEqual(p.rating(self.a,"fr"),0)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"profile.json"
            p.save(path)
            q=PreferenceProfile.load(path)
            self.assertEqual(q.rating(self.a,"en_us"),-1)
            with self.assertRaises(FileExistsError):q.save(path)
            q.rate(self.a,"en_us",0)
            self.assertFalse(q.entries)
    def test_feedback_changes_score_and_discovery(self):
        p=PreferenceProfile()
        p.rate(self.a,"en_us",1);p.rate(self.b,"en_us",-1)
        near=Blend("near","scylla","gwen",.41)
        far=Blend("far","felix","poppy",.69)
        self.assertGreater(preference_score(p,near,"en_us"),preference_score(p,far,"en_us"))
        opts=dict(count=6,parent_count=2,seed=23,alpha=1)
        rows=guided_discovery(self.voices,"en_us",p,**opts)
        self.assertEqual(rows,guided_discovery(self.voices,"en_us",p,**opts))
        neutral=guided_discovery(self.voices,"en_us",PreferenceProfile(),**opts)
        self.assertNotEqual(rows,neutral)
        self.assertGreater(sum(preference_score(p,b,"en_us") for b in rows),sum(preference_score(p,b,"en_us") for b in neutral))
        self.assertEqual(len({design_key(b) for b in rows}),6)
        self.assertTrue(all(len(b.parents)==2 and "ink" not in b.parents for b in rows))
    def test_no_rating_cross_locale_and_invalid_values(self):
        p=PreferenceProfile();p.rate(self.a,"fr",1)
        self.assertEqual(preference_score(p,self.a,"en_us"),0)
        for value in (True,2,"like"):
            with self.assertRaises(ValueError):p.rate(self.a,"en_us",value)
        with self.assertRaises(ValueError):p.rate(self.a,"xx",1)
    def test_key_ignores_name_but_preserves_independent_axes(self):
        a=Mixture("a",("scylla","gwen","poppy"),(.2,.3,.5))
        b=Mixture("b",("poppy","scylla","gwen"),(.5,.2,.3))
        self.assertEqual(design_key(a),design_key(b))
        self.assertNotEqual(design_key(a),design_key(Mixture("c",a.parents,a.weights,prosody=(1,0,0))))
