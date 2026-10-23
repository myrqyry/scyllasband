"""Protect the atomic same-filesystem bundle swap and its rollback."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scyllasband.download import download_bundle


class BundleDownloadTest(unittest.TestCase):
    def test_new_bundle_atomically_replaces_existing_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            target = parent / "litert"
            target.mkdir()
            (target / "marker.txt").write_text("old")

            def fake_snapshot(**kwargs):
                source = Path(kwargs["local_dir"]) / "litert"
                source.mkdir()
                (source / "marker.txt").write_text("new")

            with patch("scyllasband.download._require_snapshot_download", return_value=fake_snapshot):
                result = download_bundle(models_dir=parent, validate=False)
            self.assertEqual(result, target.resolve())
            self.assertEqual((target / "marker.txt").read_text(), "new")
            self.assertEqual(sorted(p.name for p in parent.iterdir()), ["litert"])

    def test_failed_promote_restores_the_existing_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            target = parent / "litert"
            target.mkdir()
            (target / "marker.txt").write_text("old")

            def fake_snapshot(**kwargs):
                source = Path(kwargs["local_dir"]) / "litert"
                source.mkdir()
                (source / "marker.txt").write_text("new")

            real_rename = Path.rename

            def fail_promote(source, destination):
                if source.parent.name.startswith(".scyllasband_bundle_"):
                    raise PermissionError("simulated failed promote")
                return real_rename(source, destination)

            with patch("scyllasband.download._require_snapshot_download", return_value=fake_snapshot):
                with patch.object(Path, "rename", fail_promote):
                    with self.assertRaisesRegex(PermissionError, "failed promote"):
                        download_bundle(models_dir=parent, validate=False)
            self.assertEqual((target / "marker.txt").read_text(), "old")
            self.assertEqual(sorted(p.name for p in parent.iterdir()), ["litert"])
