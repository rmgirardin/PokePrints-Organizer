import errno
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection, IncompleteRead
from pathlib import Path
from unittest.mock import patch

import app
import library

SAMPLE = library.HERE / "sample"


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.source = self.base / "drive"
        self.home = self.base / "catalog"
        shutil.copytree(SAMPLE, self.source)

    def rows(self):
        with closing(library.connect(self.home)) as db:
            return [
                dict(row)
                for row in db.execute("SELECT * FROM projects ORDER BY folder")
            ]

    def scan(self):
        return library.scan(self.home, self.source, "monthly")

    @contextmanager
    def serve(self):
        with app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server:
            server.home = self.home
            thread = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.01}
            )
            thread.start()
            try:
                yield server.server_port
            finally:
                server.shutdown()
                thread.join()

    def test_interrupted_transfer_ends_without_appending_an_error(self):
        def fail_after_prefix(source, destination):
            destination.write(b"partial")
            raise OSError("simulated read interruption")

        with (
            patch.object(app.shutil, "copyfileobj", side_effect=fail_after_prefix),
            self.serve() as port,
            closing(HTTPConnection("127.0.0.1", port)) as client,
        ):
            client.request("GET", "/app.js")
            response = client.getresponse()
            self.assertEqual(response.status, 200)
            with self.assertRaises(IncompleteRead) as error:
                response.read()
            self.assertEqual(error.exception.partial, b"partial")
            client.request("GET", "/assets/" + "a" * 64 + "/stl")
            response = client.getresponse()
            self.assertEqual(response.status, 404)
            self.assertIn("error", json.load(response))

    def test_static_revalidation_and_model_cache_policy(self):
        self.scan()
        files = json.loads(self.rows()[0]["files"])
        script = self.base / "test.js"
        script.write_text("one")
        with (
            patch.dict(app.STATIC, {"/test.js": (str(script), "text/javascript")}),
            self.serve() as port,
            closing(HTTPConnection("127.0.0.1", port)) as client,
        ):

            def get(path, headers=None):
                client.request("GET", path, headers=headers or {})
                response = client.getresponse()
                return response.status, response.headers, response.read()

            _, headers, content = get("/test.js")
            self.assertEqual(content, b"one")
            conditional = {"If-None-Match": headers["ETag"]}
            status, headers, content = get("/test.js", conditional)
            self.assertEqual((status, content), (304, b""))
            self.assertIsNone(headers.get("Content-Length"))
            script.write_text("updated")
            self.assertEqual(get("/test.js", conditional)[2], b"updated")
            for file in files:
                ext = Path(file["path"]).suffix[1:].lower()
                _, headers, _ = get("/assets/" + file["asset"] + "/" + ext)
                self.assertIn(
                    "no-store" if ext == "stl" else "immutable",
                    headers["Cache-Control"],
                )

    def test_browse_index_reads_only_local_labels_and_groups_each_project_once(self):
        (self.source / "January 2026" / "Unknown").mkdir()
        self.scan()
        self.source.rename(self.base / "offline")
        with closing(library.connect(self.home)) as db:
            db.execute(
                "UPDATE projects SET tags=? WHERE folder LIKE '%Display'",
                (json.dumps(["Togepi", "togepi", "Eevee"]),),
            )

            def forbid_file_lists(action, table, column, *_):
                if action == sqlite3.SQLITE_READ and (table, column) == (
                    "projects",
                    "files",
                ):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            db.set_authorizer(forbid_file_lists)
            groups = app.browse(db, None, "")["groups"]
            self.assertEqual(
                [(g["name"], g["number"], g["count"]) for g in groups],
                [("Eevee", 133, 1), ("Togepi", 175, 1), ("Unassigned", None, 1)],
            )
            db.set_authorizer(lambda *_: sqlite3.SQLITE_OK)
            selected = app.browse(db, "togepi", "egg")["projects"]
            self.assertEqual([p["title"] for p in selected], ["Togepi Egg Display"])
            self.assertNotIn("files", selected[0])
            self.assertEqual(app.browse(db, "", "")["projects"][0]["title"], "Unknown")

    def test_cached_browse_and_detail_do_not_probe_disconnected_source(self):
        self.scan()
        (row,) = self.rows()
        self.source.rename(self.base / "offline")
        with app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as server:
            server.home = self.home
            thread = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.01}
            )
            thread.start()
            try:
                with closing(
                    HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                ) as client:
                    project_url = "/api/projects/" + row["id"]
                    with patch.object(
                        app,
                        "online",
                        side_effect=AssertionError("Unexpected source probe"),
                    ):
                        for url in (
                            "/api/browse",
                            "/api/browse?pokemon=togepi",
                            project_url + "?cached=1",
                        ):
                            client.request("GET", url)
                            response = client.getresponse()
                            self.assertEqual(response.status, 200)
                            self.assertTrue(json.load(response))
                    file = json.loads(row["files"])[0]
                    client.request(
                        "POST",
                        project_url + "/reveal",
                        json.dumps({"path": file["path"]}),
                        {
                            "Origin": f"http://127.0.0.1:{server.server_port}",
                            "Content-Type": "application/json",
                        },
                    )
                    response = client.getresponse()
                    self.assertEqual(response.status, 409)
                    self.assertIn("Reconnect", json.load(response)["error"])
            finally:
                server.shutdown()
                thread.join()

    def test_aliases_group_and_search_without_changing_saved_tags(self):
        self.scan()
        tags = ["NidoranF", "Nidoran♀", "Favorites"]
        with closing(library.connect(self.home)) as db, db:
            db.execute("UPDATE projects SET tags=?", (json.dumps(tags),))
            for spelling in ("NidoranF", "Nidoran♀", "Nidoran-F"):
                groups = app.browse(db, None, spelling)["groups"]
                self.assertEqual(
                    [(g["name"], g["count"], g["number"]) for g in groups],
                    [("Favorites", 1, None), ("Nidoran-F", 1, 29)],
                )
                self.assertEqual(
                    app.browse(db, spelling, "")["projects"][0]["tags"], tags
                )

    def test_cached_species_refresh_with_source_disconnected(self):
        project = self.source / "January 2026" / "Suicine"
        project.mkdir()
        (project / "June_DeoxysAttack_body.stl").write_bytes(b"model")
        self.scan()
        with closing(library.connect(self.home)) as db, db:
            db.execute("PRAGMA user_version=0")
            db.execute("""UPDATE projects SET detected='["Cleffa"]', tags='[]',
                       title='Favorite' WHERE folder LIKE '%Suicine'""")
        self.source.rename(self.base / "offline")
        for _ in range(2):
            with closing(library.connect(self.home)) as db:
                row = db.execute(
                    "SELECT * FROM projects WHERE title='Favorite'"
                ).fetchone()
                self.assertEqual(
                    json.loads(row["detected"]), ["Cleffa", "Deoxys", "Suicune"]
                )
                self.assertEqual(json.loads(row["tags"]), [])
        self.assertEqual(
            library.species("Browt Gecqua Pombon"), {"Browt", "Gecqua", "Pombon"}
        )

    def test_thumbnail_retained_until_last_photo_reference_is_removed(self):
        project = self.source / "January 2026" / "Other"
        project.mkdir()
        original = next(self.source.rglob("*.jpg"))
        duplicate = project / "duplicate.jpg"
        shutil.copyfile(original, duplicate)
        self.scan()
        row = next(r for r in self.rows() if r["folder"].endswith("/Other"))
        key = json.loads(row["files"])[0]["asset"]
        thumb = self.home / "thumbnails" / (key + ".jpg")
        thumb.parent.mkdir()
        thumb.touch()
        original.unlink()
        self.scan()
        self.assertTrue(thumb.is_file())
        duplicate.unlink()
        self.scan()
        self.assertFalse(thumb.exists())
        self.assertFalse((self.home / "assets" / key).exists())

    def test_thumbnail_requests_share_conversions_and_release_deleted_photos(self):
        keys = [f"{i:02x}" + "a" * 62 for i in range(8)]
        assets = self.home / "assets"
        assets.mkdir(parents=True)
        for key in keys:
            (assets / key).touch()
        active = peak = 0
        lock = threading.Lock()

        def convert(args, **kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            Path(args[-1]).write_bytes(b"preview")
            with lock:
                active -= 1

        with (
            patch.object(app.subprocess, "run", side_effect=convert) as converter,
            ThreadPoolExecutor(max_workers=16) as pool,
        ):
            outputs = list(pool.map(lambda k: app.thumbnail(self.home, k), keys * 2))
        self.assertTrue(all(p.read_bytes() == b"preview" for p in outputs))
        self.assertEqual(converter.call_count, len(keys))
        self.assertLessEqual(peak, 4)
        outputs[0].unlink()

        def remove_during_conversion(args, **kwargs):
            Path(args[-3]).unlink()
            Path(args[-1]).write_bytes(b"preview")

        with (
            patch.object(app.subprocess, "run", side_effect=remove_during_conversion),
            self.assertRaises(FileNotFoundError),
        ):
            app.thumbnail(self.home, keys[0])
        self.assertFalse(outputs[0].exists())

    def test_rescan_reuses_assets_and_retains_corrections(self):
        self.scan()
        (first,) = self.rows()
        self.assertEqual(json.loads(first["detected"]), ["Togepi"])
        with closing(library.connect(self.home)) as db, db:
            db.execute(
                "UPDATE projects SET title='Egg display',tags='[\"Togepi\",\"Eevee\"]',cover=?",
                ("Photos/Separate parts.jpg",),
            )
        with patch(
            "library.cache_file", side_effect=AssertionError("unexpected recache")
        ):
            self.scan()
        (second,) = self.rows()
        data = library.describe(second, detail=True)
        self.assertEqual(
            (data["id"], data["title"], data["tags"], data["coverPath"]),
            (
                first["id"],
                "Egg display",
                ["Togepi", "Eevee"],
                "Photos/Separate parts.jpg",
            ),
        )

    def test_disconnection_and_interrupted_scan_preserve_inventory(self):
        self.scan()
        original = self.rows()
        (self.source / "January 2026" / "Z Project").mkdir()
        read = library.inventory

        def fail_after_one(project, *args):
            if project.name == "Z Project":
                raise PermissionError("Unreadable project")
            return read(project, *args)

        with (
            patch("library.inventory", side_effect=fail_after_one),
            self.assertRaises(PermissionError),
        ):
            self.scan()
        self.assertEqual(original, self.rows())
        self.source.rename(self.base / "disconnected")
        with self.assertRaises(FileNotFoundError):
            self.scan()
        self.source.mkdir()  # An ordinary directory now occupies the former mount path.
        with self.assertRaisesRegex(ValueError, "different source"):
            self.scan()
        self.assertEqual(original, self.rows())
        for f in json.loads(original[0]["files"]):
            self.assertTrue((self.home / "assets" / f["asset"]).is_file())

    def test_separate_projects_and_resolved_shortcuts(self):
        sorted_root = self.base / "sorted"
        for species in ("A", "B", "C"):
            (sorted_root / species).mkdir(parents=True)
        for species in ("A", "B"):
            (sorted_root / species / "Same name").mkdir()
        (sorted_root / "C" / "Alias").symlink_to("../A/Same name")
        (sorted_root / "C" / "Unresolved").symlink_to("../missing")
        count, warnings = library.scan(self.home, sorted_root, "sorted")
        self.assertEqual(count, 2)
        self.assertTrue(any("Unresolved" in w for w in warnings))
        rows = self.rows()
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])
        self.assertEqual(json.loads(rows[0]["detected"]), ["A", "C"])

    def test_sorted_species_models_stay_separate_from_child_projects(self):
        root = self.base / "sorted"
        group = root / "Arcanine"
        nested = group / "Hisuian Arcanine"
        (nested / "Parts").mkdir(parents=True)
        (nested / "Parts" / "Body.stl").write_bytes(b"variant")
        (group / "Body.STL").write_bytes(b"original")
        (group / "Cover.jpg").touch()
        (group / "Shortcut").symlink_to(nested)
        gallery = root / "Eevee"
        gallery.mkdir()
        (gallery / "Cover.jpg").touch()
        (gallery / "Shortcut").symlink_to(group)
        for _ in range(2):
            count, warnings = library.scan(self.home, root, "sorted")
            self.assertEqual(count, 2)
            self.assertEqual(len(warnings), 1)
            self.assertIn("Eevee/Cover.jpg", warnings[0])
            parent, child = self.rows()
            self.assertEqual(parent["folder"], "Arcanine")
            self.assertIn("Eevee", json.loads(parent["detected"]))
            self.assertEqual(
                [f["path"] for f in json.loads(parent["files"])],
                ["Body.STL", "Cover.jpg"],
            )
            self.assertEqual(
                [f["path"] for f in json.loads(child["files"])], ["Parts/Body.stl"]
            )

    def test_cache_full_preserves_old_previews_and_records_new_file(self):
        self.scan()
        (old,) = self.rows()
        (self.source / "January 2026" / "Togepi Egg Display" / "Extra.stl").write_bytes(
            b"extra"
        )
        with patch(
            "library.cache_file", side_effect=OSError(errno.ENOSPC, "Storage full")
        ):
            _, warnings = self.scan()
        files = {f["path"]: f for f in json.loads(self.rows()[0]["files"])}
        self.assertTrue(warnings)
        self.assertIsNone(files["Extra.stl"]["asset"])
        for f in json.loads(old["files"]):
            self.assertEqual(files[f["path"]]["asset"], f["asset"])

    def test_loose_file_does_not_hide_siblings_or_tags(self):
        self.scan()
        project = self.source / self.rows()[0]["folder"]
        (project.parent / "Loose.stl").touch()
        (project / "Eevee.stl").touch()
        count, warnings = self.scan()
        self.assertEqual(count, 1)
        self.assertTrue(any("Loose.stl" in w for w in warnings))
        self.assertFalse(self.rows()[0]["missing"])
        self.assertEqual(json.loads(self.rows()[0]["detected"]), ["Eevee", "Togepi"])

    @unittest.skipUnless(sys.platform == "darwin", "macOS bookmark fixture")
    def test_native_alias_and_unresolved_entries(self):
        root = self.base / "Sorted by Pokémon"
        project = root / "Flabébé" / "Flower Display"
        project.mkdir(parents=True)
        group = root / "Cleffa"
        group.mkdir()
        bookmark = """ObjC.import('Foundation'); function run(a) {
            const data = $.NSURL.fileURLWithPath(a[0]).bookmarkDataWithOptionsIncludingResourceValuesForKeysRelativeToURLError(1024,$(),$(),$());
            return $.NSURL.writeBookmarkDataToURLOptionsError(data,$.NSURL.fileURLWithPath(a[1]),1024,$());
        }"""
        result = subprocess.check_output(
            [
                "/usr/bin/osascript",
                "-l",
                "JavaScript",
                "-e",
                bookmark,
                str(project),
                str(group / "Bookmark"),
            ],
            text=True,
        )
        self.assertEqual(result.strip(), "true")
        (group / "Notes.txt").write_text("archive notes")
        (group / "Self").symlink_to("Self")
        count, warnings = library.scan(self.home, root, "sorted")
        self.assertEqual(count, 1)
        self.assertIn("Cleffa", json.loads(self.rows()[0]["detected"]))
        self.assertEqual(len(warnings), 2)
        self.assertTrue(any("Notes.txt" in w for w in warnings))
        self.assertTrue(any("Self" in w for w in warnings))

        (group / "Bookmark").rename(group / "Bookmark.jpg")
        (group / "Body.stl").touch()
        count, _ = library.scan(self.home, root, "sorted")
        self.assertEqual(count, 2)
        direct, target = self.rows()
        self.assertEqual([f["path"] for f in json.loads(direct["files"])], ["Body.stl"])
        self.assertIn("Cleffa", json.loads(target["detected"]))

    def test_reused_path_keeps_projects_and_previews_separate(self):
        self.scan()
        first = self.rows()[0]
        with closing(library.connect(self.home)) as db, db:
            db.execute("UPDATE projects SET title='My corrected title'")
        project = self.source / first["folder"]
        moved = self.base / "away"
        project.rename(moved)
        project.mkdir()
        (project / "unrelated.stl").touch()
        _, warnings = self.scan()
        self.assertTrue(any("identity changed" in w for w in warnings))
        old, new = sorted(self.rows(), key=lambda row: -row["missing"])
        self.assertEqual(
            (old["id"], old["title"], old["files"]),
            (first["id"], "My corrected title", first["files"]),
        )
        self.assertIsNone(new["title"])
        self.assertNotEqual(new["id"], old["id"])
        project.rename(self.base / "other")
        moved.rename(project)
        self.scan()
        self.assertEqual(
            [r["id"] for r in self.rows() if not r["missing"]], [old["id"]]
        )

    def test_cache_full_retains_changed_preview_and_retries(self):
        self.scan()
        row = self.rows()[0]
        item = json.loads(row["files"])[0]
        path = self.source / row["folder"] / item["path"]
        path.write_bytes(b"updated fixture")
        with patch("library.cache_file", side_effect=OSError(errno.ENOSPC, "full")):
            self.scan()
        stale = json.loads(self.rows()[0]["files"])[0]
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["asset"], item["asset"])
        self.scan()
        current = json.loads(self.rows()[0]["files"])[0]
        self.assertFalse(current["stale"])
        self.assertNotEqual(current["asset"], item["asset"])
        self.assertFalse((self.home / "assets" / item["asset"]).exists())

    def test_failed_scan_reclaims_new_blobs_and_preserves_concurrent_edit(self):
        self.scan()
        before = set((self.home / "assets").iterdir())
        row = self.rows()[0]
        (self.source / row["folder"] / "new.stl").write_bytes(b"new STL")
        (self.source / row["folder"]).with_name("Z").mkdir()
        inventory = library.inventory

        def read(project, *args):
            if project.name == "Z":
                raise PermissionError("Unreadable")
            with (
                closing(
                    sqlite3.connect(self.home / "catalog.sqlite3", timeout=0)
                ) as db,
                db,
            ):
                db.execute("UPDATE projects SET title='Concurrent edit'")
            return inventory(project, *args)

        with (
            patch("library.inventory", side_effect=read),
            self.assertRaises(PermissionError),
        ):
            self.scan()
        self.assertEqual(before, set((self.home / "assets").iterdir()))
        self.assertEqual(self.rows()[0]["title"], "Concurrent edit")
        self.assertEqual(self.rows()[0]["files"], row["files"])

    def test_old_database_keeps_corrections_and_accepts_metadata_changes(self):
        self.scan()
        first = self.rows()[0]
        files = json.loads(first["files"])
        for f in files:
            f["signature"].append(1)  # Earlier signatures included ctime.
        with closing(sqlite3.connect(self.home / "catalog.sqlite3")) as db, db:
            db.execute("DROP TABLE projects")
            db.execute("""CREATE TABLE projects(id TEXT PRIMARY KEY,root TEXT,folder TEXT,detected TEXT,
                       files TEXT,missing INTEGER,title TEXT,tags TEXT,cover TEXT, UNIQUE(root,folder))""")
            db.execute(
                "INSERT INTO projects VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    first["id"],
                    first["root"],
                    first["folder"],
                    first["detected"],
                    json.dumps(files),
                    0,
                    "Saved",
                    "[]",
                    None,
                ),
            )
        path = self.source / first["folder"] / files[0]["path"]
        path.chmod(0o600)
        with patch(
            "library.cache_file", side_effect=AssertionError("unexpected recache")
        ):
            self.scan()
        row = self.rows()[0]
        self.assertEqual((row["id"], row["title"]), (first["id"], "Saved"))
        self.assertTrue(row["identity"])

    def test_nested_catalog_rejected_before_writing(self):
        nested = self.source / "local-data"
        with self.assertRaises(ValueError):
            library.scan(nested, self.source, "monthly")
        self.assertFalse(nested.exists())

    def test_missing_project_retains_identity_and_inventory(self):
        self.scan()
        (first,) = self.rows()
        proj = self.source / first["folder"]
        moved = self.base / "removed"
        proj.rename(moved)
        self.scan()
        (missing,) = self.rows()
        self.assertTrue(missing["missing"])
        self.assertEqual(missing["files"], first["files"])
        moved.rename(proj)
        self.scan()
        (restored,) = self.rows()
        self.assertEqual(restored["id"], first["id"])
        self.assertFalse(restored["missing"])


if __name__ == "__main__":
    unittest.main()
