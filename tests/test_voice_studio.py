import json
import tempfile
import unittest
from pathlib import Path
from scyllasband.voice_blend import Blend
from scyllasband.voice_studio import DesignBook, common_languages, sweep, PreviewSpec

class StudioTest(unittest.TestCase):
    def test_project_roundtrip_and_no_unintended_overwrite(self):
        book=DesignBook([Blend("silk","scylla","gwen",.5)])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"design.json"
            book.save(path)
            self.assertEqual(DesignBook.load(path).blends,book.blends)
            with self.assertRaises(FileExistsError):
                DesignBook([]).save(path)
            self.assertEqual(DesignBook.load(path).blends,book.blends)

    def test_invalid_and_duplicate_designs_rejected(self):
        for rows in ([Blend("bad/dir","scylla","gwen",.5)],
                     [Blend("gwen","scylla","gwen",.5)],
                     [Blend("bad","scylla","gwen",float("nan"))],
                     [Blend("one","scylla","gwen",.5),Blend("one","scylla","poppy",.4)]):
            with self.assertRaises(ValueError): DesignBook(rows)

    def test_sweep_has_exact_endpoints_and_distinct_interior(self):
        rows=sweep("test","scylla","gwen",5)
        self.assertEqual([x.weight for x in rows],[0,.25,.5,.75,1])
        self.assertEqual(len({x.name for x in rows}),5)

    def test_common_languages_and_preview_validation(self):
        voices={"scylla":{"languages":["en_us","fr"]},"ink":{"languages":["en_gb","fr"]}}
        self.assertEqual(common_languages(voices,"scylla","ink"),["fr"])
        for spec in (PreviewSpec("", "fr"),PreviewSpec("Hello","fr",steps=0),PreviewSpec("a"*501,"fr")):
            with self.assertRaises(ValueError): spec.validate(["fr"])
        with self.assertRaises(ValueError): PreviewSpec("Hello","en_us").validate(["fr"])

    def test_malformed_project_cannot_create_arbitrary_paths(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"bad.json"
            path.write_text(json.dumps({"schema":1,"blends":[dict(name="../bad",a="scylla",b="gwen",weight=.5)]}))
            with self.assertRaises(ValueError): DesignBook.load(path)

    def test_independent_conditioning_recipe_and_legacy_defaults(self):
        from scyllasband.voice_blend import conditioning_weight
        b=Blend("split","scylla","gwen",.4,identity=.1,prosody=.8,vocoder=.6)
        self.assertEqual([conditioning_weight(b,k) for k in ("identity","prosody","vocoder")],[.1,.8,.6])
        legacy=Blend("old","scylla","gwen",.4)
        self.assertEqual([conditioning_weight(legacy,k) for k in ("identity","prosody","vocoder")],[.4]*3)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"recipe.json"
            DesignBook([b,legacy]).save(path)
            self.assertEqual(DesignBook.load(path).blends,(b,legacy))
            self.assertEqual(json.loads(path.read_text())["schema"],2)
        for field in ("identity","prosody","vocoder"):
            for value in (-.1,1.1,float("nan"),True,"0.5"):
                with self.assertRaises(ValueError):
                    DesignBook([Blend("bad","scylla","gwen",.5,**{field:value})])

    def test_axis_sweep_holds_other_conditioning_constant(self):
        b=Blend("split","scylla","gwen",.4,identity=.1,prosody=.8,vocoder=.6)
        rows=sweep(b.name,b.a,b.b,5,design=b,axis="vocoder")
        self.assertEqual([x.vocoder for x in rows],[0,.25,.5,.75,1])
        self.assertTrue(all(x.identity==.1 and x.prosody==.8 and x.weight==.4 for x in rows))
        with self.assertRaises(ValueError): sweep(b.name,b.a,b.b,5,design=b,axis="pitch")
