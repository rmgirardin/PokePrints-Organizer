import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from html import unescape
from pathlib import Path

from library import HERE, refresh_metadata, scan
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
        for html in (detail, (site / "index.html").read_text()):
            self.assertIn('src="/tools/pokeprints/switch.js"', html)
        self.assertIn("connect-src http://127.0.0.1:8765/api/gallery-ready;", (snapshot / "public/_headers").read_text())
        self.assertIn("Egg &amp; stand", detail)
        self.assertIn(f"http://127.0.0.1:8765/projects/{project_id}#parts", detail)
        self.assertIn("Parts/01 - Egg.stl", detail)
        self.assertLess(
            detail.index("Photos/Separate parts.jpg"), detail.index("Photos/Cover.jpg")
        )
        self.assertNotIn(str(self.root), detail)
        files = [p for p in site.rglob("*") if p.is_file()]
        self.assertEqual(
            sorted(p.suffix for p in files),
            [".css", ".html", ".html", ".jpg", ".jpg", ".js", ".js"],
        )
        local_hashes = {f["asset"] for f in json.loads(raw_files)}
        self.assertFalse(
            any(
                hashlib.sha256(p.read_bytes()).hexdigest() in local_hashes
                for p in files
            )
        )

    def test_collection_pages_keep_member_photos_and_links_after_export(self):
        directory = self.source / "January 2026/Togepi Egg Display"
        photo, group = "Photos/Cover.jpg", "Photos/Separate parts.jpg"
        (directory / "pokeprints.json").write_text(
            json.dumps(
                {
                    "photos": {
                        photo: {"category": "Clay", "pokemon": ["Togepi"]},
                        group: {
                            "category": "Full renders",
                            "pokemon": ["Togepi", "Eevee"],
                        },
                    },
                    "shared": [group],
                    "members": {
                        "egg": {
                            "title": "Holiday Egg",
                            "pokemon": ["Togepi"],
                            "files": [photo, "Parts/01 - Egg.stl"],
                        },
                        "stand": {
                            "title": "Holiday Stand",
                            "pokemon": ["Eevee"],
                            "files": ["Parts/02 - Shell stand.stl"],
                        },
                    },
                }
            )
        )
        refresh_metadata(self.home, self.source)
        site = export_gallery(self.home) / "public/tools/pokeprints"
        index = (site / "index.html").read_text()
        parent = next((site / "projects").iterdir())
        egg = (parent / "egg/index.html").read_text()
        stand = (parent / "stand/index.html").read_text()
        self.assertIn("Holiday Egg", index)
        self.assertIn("Holiday Stand", index)
        self.assertIn("Related", egg)
        self.assertIn(f"{parent.name}/stand/", egg)
        self.assertIn("?member=egg#parts", egg)
        self.assertIn(parent.name, json.loads(unescape(re.search(r'data-extra-paths="([^"]*)"', index)[1])))
        self.assertIn("<h2>Clay</h2>", egg)
        self.assertNotIn("Parts/02", egg)
        self.assertIn("Collection photo", stand)
        self.assertIn("<h2>Full renders</h2>", stand)
        self.assertIn("In this collection", (parent / "index.html").read_text())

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

    def test_species_picker_groups_each_project_using_its_saved_labels(self):
        month = self.source / "January 2026"
        (month / "Togepi Egg Display/pokeprints.json").write_text(
            json.dumps({"pokemon": ["Togepi", "NidoranF", "Nidoran♀", "Egg & stand"]})
        )
        (month / "Unknown").mkdir()
        (month / "Unknown/pokeprints.json").write_text('{"pokemon":[]}')
        scan(self.home, self.source, "monthly")
        self.source.rename(self.root / "Offline")

        site = export_gallery(self.home) / "public/tools/pokeprints"
        page = (site / "index.html").read_text()
        options = re.findall(r'<option value="([^"]*)">([^<]*)</option>', page)
        self.assertEqual(
            options,
            [
                ("egg stand", "Egg &amp; stand"),
                ("nidoran f", "Nidoran-F"),
                ("togepi", "Togepi"),
                ("", "Unassigned"),
            ],
        )
        aliases = json.loads(unescape(re.search(r'data-aliases="([^"]*)"', page)[1]))
        self.assertEqual(aliases["nidoranf"], "nidoran f")
        cards = [
            json.loads(unescape(value))
            for value in re.findall(r'data-pokemon="([^"]*)"', page)
        ]
        self.assertEqual(cards, [["togepi", "nidoran f", "egg stand"], [""]])

    def test_snapshot_uses_file_corrections_and_omits_private_notes(self):
        sidecar = self.source / "January 2026/Togepi Egg Display/pokeprints.json"
        sidecar.write_text(
            '{"title":"Corrected sculpt","pokemon":["Cleffa"],"notes":"private test note"}'
        )
        refresh_metadata(self.home, self.source)
        self.source.rename(self.root / "Offline")
        snapshot = export_gallery(self.home)
        detail = next(
            (snapshot / "public/tools/pokeprints/projects").glob("*/index.html")
        ).read_text()
        self.assertIn("Corrected sculpt", detail)
        self.assertIn("Cleffa", detail)
        self.assertNotIn("private test note", detail)
        self.assertNotIn("pokeprints.json", detail)
