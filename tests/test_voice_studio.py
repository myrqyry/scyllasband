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
