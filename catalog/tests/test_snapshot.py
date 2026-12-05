import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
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
        project_page = site / "projects" / project_id
        detail = json.loads((project_page / "project.json").read_text())
        source = (HERE / "web/index.html").read_text()
        for page in (site, project_page):
            self.assertEqual((page / "index.html").read_text(), source.replace(
                '<base href="/">', '<base href="/tools/pokeprints/">'))
        for name in ("style.css", "pokemon-icons.webp", "app.js", "snapshot-data.js"):
            self.assertEqual((site / name).read_bytes(), (HERE / "web" / name).read_bytes())
        self.assertIn("connect-src 'self' http://127.0.0.1:8765/api/gallery-ready;",
                      (snapshot / "public/_headers").read_text())
        self.assertEqual(detail["title"], "Egg & stand")
        self.assertEqual(detail["coverPath"], "Photos/Separate parts.jpg")
        model = next(f for f in detail["files"] if f["path"] == "Parts/01 - Egg.stl")
        self.assertNotIn("asset", model)
        for field in ("notes", "root", "folder", "metadataFields", "chosenCover"):
            self.assertNotIn(field, detail)
        files = [p for p in site.rglob("*") if p.is_file()]
        self.assertEqual(set(p.suffix for p in files), {".css", ".html", ".jpg", ".js", ".json", ".webp"})
        for f in site.rglob("*.json"):
            self.assertNotIn(str(self.root), f.read_text())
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
        index = json.loads((site / "catalog.json").read_text())
        self.assertEqual({e["title"] for e in index["entries"]}, {"Holiday Egg", "Holiday Stand"})
        parent = next((site / "projects").iterdir())
        self.assertEqual(set(index["paths"]), {parent.name, parent.name + "/egg", parent.name + "/stand"})
        egg = json.loads((parent / "egg/project.json").read_text())
        stand = json.loads((parent / "stand/project.json").read_text())
        self.assertEqual(egg["member"], "egg")
        self.assertEqual(egg["photos"][photo]["category"], "Clay")
        self.assertNotIn("Parts/02 - Shell stand.stl", [f["path"] for f in egg["files"]])
        self.assertEqual([f["path"] for f in stand["sharedPhotos"]], [group])
        self.assertEqual(stand["photos"][group]["category"], "Full renders")
        self.assertEqual({m["key"] for m in egg["members"]}, {"egg", "stand"})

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

    def test_species_index_groups_each_project_using_its_saved_labels(self):
        month = self.source / "January 2026"
        (month / "Togepi Egg Display/pokeprints.json").write_text(
            json.dumps({"pokemon": ["Togepi", "NidoranF", "Nidoran♀", "Egg & stand"]})
        )
        (month / "Unknown").mkdir()
        (month / "Unknown/pokeprints.json").write_text('{"pokemon":[]}')
        scan(self.home, self.source, "monthly")
        self.source.rename(self.root / "Offline")

        site = export_gallery(self.home) / "public/tools/pokeprints"
        index = json.loads((site / "catalog.json").read_text())
        self.assertEqual([(g["key"], g["name"]) for g in index["groups"]], [
            ("egg stand", "Egg & stand"), ("nidoran f", "Nidoran-F"), ("togepi", "Togepi"), ("", "Unassigned"),
        ])
        self.assertEqual(next(g for g in index["groups"] if g["key"] == "togepi")["number"], 175)
        self.assertEqual(index["aliases"]["nidoranf"], "nidoran f")
        self.assertEqual([p["groups"] for p in index["entries"]], [["togepi", "nidoran f", "egg stand"], [""]])

    def test_snapshot_uses_file_corrections_and_omits_private_notes(self):
        sidecar = self.source / "January 2026/Togepi Egg Display/pokeprints.json"
        sidecar.write_text(
            '{"title":"Corrected sculpt","pokemon":["Cleffa"],"notes":"private test note"}'
        )
        refresh_metadata(self.home, self.source)
        self.source.rename(self.root / "Offline")
        snapshot = export_gallery(self.home)
        detail = next(
            (snapshot / "public/tools/pokeprints/projects").glob("*/project.json")
        ).read_text()
        self.assertIn("Corrected sculpt", detail)
        self.assertIn("Cleffa", detail)
        self.assertNotIn("private test note", detail)
        self.assertNotIn("pokeprints.json", detail)
