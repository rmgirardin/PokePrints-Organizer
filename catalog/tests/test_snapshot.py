import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from library import HERE, scan
from snapshot import export_gallery


@unittest.skipUnless(sys.platform == "darwin", "gallery photos use macOS Image I/O")
class SnapshotTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "Source"
        self.home = self.root / "Catalog"
        shutil.copytree(HERE / "sample", self.source)
        scan(self.home, self.source, "monthly")

    def test_offline_snapshot_contains_only_browsing_data(self):
        self.source.rename(self.root / "Unplugged")
        with closing(sqlite3.connect(self.home / "catalog.sqlite3")) as db, db:
            project_id, raw_files = db.execute(
                "SELECT id,files FROM projects"
            ).fetchone()
            db.execute(
                "UPDATE projects SET title=?, cover=?",
                ("Egg & stand", "Photos/Separate parts.jpg"),
            )
        snapshot = export_gallery(self.home)
        site = snapshot / "public/tools/pokeprints"
        detail = (site / "projects" / project_id / "index.html").read_text()
        self.assertIn("Egg &amp; stand", detail)
        self.assertIn(f"http://127.0.0.1:8765/projects/{project_id}", detail)
        self.assertIn("Parts/01 - Egg.stl", detail)
        self.assertLess(
            detail.index("Photos/Separate parts.jpg"), detail.index("Photos/Cover.jpg")
        )
        self.assertNotIn(str(self.root), detail)
        files = [p for p in site.rglob("*") if p.is_file()]
        self.assertEqual(
            sorted(p.suffix for p in files),
            [".css", ".html", ".html", ".jpg", ".jpg", ".js"],
        )
        local_hashes = {f["asset"] for f in json.loads(raw_files)}
        self.assertFalse(
            any(
                hashlib.sha256(p.read_bytes()).hexdigest() in local_hashes
                for p in files
            )
        )

    def test_previous_release_and_failed_export(self):
        first = export_gallery(self.home)
        (next(self.source.rglob("Separate parts.jpg"))).unlink()
        scan(self.home, self.source, "monthly")
        second = export_gallery(self.home, first.name)
        self.assertEqual(len(json.loads((second / "photos.json").read_text())), 1)
        photos = "public/tools/pokeprints/photos"
        self.assertEqual(
            {p.name for p in (first / photos).iterdir()},
            {p.name for p in (second / photos).iterdir()},
        )
        third = export_gallery(self.home, second.name)
        self.assertEqual(len(list((third / photos).iterdir())), 1)
        bad = next(self.source.rglob("Cover.jpg"))
        bad.write_bytes(next(self.source.rglob("*.stl")).read_bytes())
        scan(self.home, self.source, "monthly")
        with self.assertRaisesRegex(ValueError, "could not be decoded"):
            export_gallery(self.home)
        self.assertEqual(set(first.parent.iterdir()), {first, second, third})
