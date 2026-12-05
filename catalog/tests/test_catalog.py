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

    def test_launcher_recognizes_only_the_personal_catalog(self):
        with self.serve() as port, closing(HTTPConnection("127.0.0.1", port)) as client:
            for home, personal in ((self.base / "personal", False), (self.home, True)):
                with patch.object(app, "DEFAULT_HOME", home):
                    client.request("GET", "/api/status")
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(
                        json.load(response),
                        {"application": "PokePrints", "personal": personal},
                    )

    def test_nas_availability_follows_the_scanned_volume_and_project(self):
        self.scan()
        project_id = self.rows()[0]["id"]
        other = self.base / "internal"
        shutil.copytree(SAMPLE, other)
        library.scan(self.home, other, "monthly")
        with patch.object(app, "NAS_VOLUME", self.source), closing(library.connect(self.home)) as db:
            self.assertTrue(app.nas_available(db))
            self.assertTrue(app.nas_available(db, project_id))
            self.assertFalse(app.nas_available(db, project_id, "egg"))
            db.execute("UPDATE projects SET metadata=? WHERE id=?", (json.dumps({"members": {"egg": {}}}), project_id))
            self.assertTrue(app.nas_available(db, project_id, "egg"))
            other_id = db.execute("SELECT id FROM projects WHERE root=?", (str(other),)).fetchone()[0]
            self.assertFalse(app.nas_available(db, other_id))
            self.assertFalse(app.nas_available(db, "unknown"))
            db.execute("UPDATE projects SET missing=1 WHERE id=?", (project_id,))
            self.assertFalse(app.nas_available(db, project_id))
            db.execute("UPDATE projects SET missing=0 WHERE id=?", (project_id,))
            self.source.rename(self.base / "unmounted")
            self.source.mkdir()
            self.assertFalse(app.nas_available(db))
            self.assertFalse(app.nas_available(db, project_id))
            self.source.rmdir()
            (self.base / "unmounted").rename(self.source)
            self.assertTrue(app.nas_available(db, project_id))

    def test_gallery_can_read_only_readiness_from_the_personal_catalog(self):
        self.scan()
        with (
            patch.object(app, "NAS_VOLUME", self.source),
            self.serve() as port,
            closing(HTTPConnection("127.0.0.1", port)) as client,
        ):
            def get(path, origin=app.GALLERY_ORIGIN):
                client.request("GET", path, headers={"Origin": origin})
                response = client.getresponse()
                return response.status, response.getheader("Access-Control-Allow-Origin"), json.load(response)

            route = "/api/gallery-ready"
            self.assertEqual(get(route), (200, app.GALLERY_ORIGIN, {"ready": False}))
            with patch.object(app, "DEFAULT_HOME", self.home):
                self.assertEqual(get(route), (200, app.GALLERY_ORIGIN, {"ready": True}))
                self.assertEqual(get(route + "?project=" + self.rows()[0]["id"])[2], {"ready": True})
                self.assertEqual(get(route + "?project=unknown")[2], {"ready": False})
                self.assertEqual(get(route, "https://elsewhere.invalid")[:2], (403, None))
                self.assertEqual(get(route, "")[:2], (403, None))
                self.assertIsNone(get("/api/browse")[1])

    def test_stalled_nas_probe_does_not_block_another_request(self):
        self.scan()
        started, release = threading.Event(), threading.Event()

        def slow_source(source):
            started.set()
            return release.wait(3)

        def get(port):
            with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as client:
                client.request("GET", "/api/gallery-ready")
                response = client.getresponse()
                return response.status, json.load(response)

        with (
            self.serve() as port,
            patch.object(app, "DEFAULT_HOME", self.home),
            patch.object(app, "NAS_VOLUME", self.source),
            patch.object(app, "online", side_effect=slow_source) as probe,
            ThreadPoolExecutor(1) as pool,
        ):
            first = pool.submit(get, port)
            try:
                self.assertTrue(started.wait(2))
                self.assertEqual(get(port)[0], 503)
                self.assertEqual(probe.call_count, 1)
            finally:
                release.set()
            self.assertEqual(first.result(), (200, {"ready": True}))
            self.assertEqual(get(port), (200, {"ready": True}))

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

    def test_themed_members_and_photo_categories_survive_an_offline_refresh(self):
        self.scan()
        row = self.rows()[0]
        sidecar = self.source / row["folder"] / "pokeprints.json"
        full, clay = "Photos/Separate parts.jpg", "Photos/Cover.jpg"
        model, stand = "Parts/01 - Egg.stl", "Parts/02 - Shell stand.stl"
        data = {
            "keywords": ["holiday"],
            "shared": [full],
            "photos": {
                full: {"category": "Full renders", "pokemon": ["Togepi"]},
                clay: {"category": "Clay", "pokemon": ["Togepi"]},
            },
            "members": {
                "egg": {"title": "Egg", "pokemon": ["Togepi"], "files": [model]},
                "stand": {
                    "title": "Stand",
                    "pokemon": ["Togepi"],
                    "files": [stand, clay],
                },
            },
        }
        sidecar.write_text(json.dumps(data))
        library.refresh_metadata(self.home, self.source)
        row = self.rows()[0]
        self.assertEqual(library.describe(row, True)["coverPath"], full)
        egg = library.describe(row, True, "egg")
        self.assertEqual([f["path"] for f in egg["files"]], [model])
        self.assertEqual(egg["coverPath"], full)
        self.assertEqual(egg["sharedPaths"], [full])
        self.assertEqual([f["path"] for f in egg["sharedPhotos"]], [full])
        self.assertEqual(library.describe(row, True, "stand")["coverPath"], full)
        data["members"]["egg"]["files"] = ["missing.stl"]
        sidecar.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "missing.stl"):
            library.refresh_metadata(self.home, self.source)
        self.source.rename(self.base / "Offline")
        with closing(library.connect(self.home)) as db:
            self.assertEqual(app.browse(db, None, "holiday")["groups"][0]["count"], 1)
            entries = app.browse(db, "togepi", "holiday")["projects"]
            self.assertEqual(len(entries), 1)
            self.assertNotIn("member", entries[0])
            self.assertEqual({p["id"] for p in entries}, {row["id"]})

    def test_joint_project_has_one_browse_card_and_separate_standalone_files(self):
        self.scan()
        row = self.rows()[0]
        sidecar = self.source / row["folder"] / "pokeprints.json"
        model, photo = "Parts/01 - Egg.stl", "Photos/Cover.jpg"
        metadata = {
            "joint": True,
            "pokemon": ["Togepi", "Eevee"],
            "members": {
                "togepi": {"title": "Togepi standalone", "pokemon": ["Togepi"], "files": [model, photo]},
            },
        }
        sidecar.write_text(json.dumps(metadata))
        library.refresh_metadata(self.home, self.source)
        with closing(library.connect(self.home)) as db:
            for species in ("togepi", "eevee"):
                card, = app.browse(db, species, "")["projects"]
                self.assertEqual(card["id"], row["id"])
                self.assertNotIn("member", card)
        row = self.rows()[0]
        statue = library.describe(row, True)
        solo = library.describe(row, True, "togepi")
        self.assertTrue(statue["joint"])
        self.assertEqual(statue["members"][0]["speciesKeys"], ["togepi"])
        self.assertFalse({model, photo}.intersection(f["path"] for f in statue["files"]))
        self.assertEqual({f["path"] for f in solo["files"]}, {model, photo})
        self.assertNotEqual(statue["coverPath"], solo["coverPath"])
        metadata["members"]["togepi"]["pokemon"] = ["Mew"]
        sidecar.write_text(json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, "standalone species"):
            library.refresh_metadata(self.home, self.source)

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

    def test_project_metadata_refresh_and_offline_fallback(self):
        self.scan()
        (row,) = self.rows()
        path = self.source / row["folder"] / "pokeprints.json"
        with closing(library.connect(self.home)) as db, db:
            db.execute("UPDATE projects SET title='Earlier correction'")
        self.assertEqual(library.refresh_metadata(self.home, self.source, True), (1, 1))
        self.assertEqual(json.loads(path.read_text())["title"], "Earlier correction")
        payload = json.dumps(
            {
                "title": "Egg parts",
                "pokemon": ["Eevee"],
                "notes": "Private print note",
                "cover": "Photos/Separate parts.jpg",
            }
        )
        path.write_text(payload)
        with patch.object(
            library, "inventory", side_effect=AssertionError("Unexpected model scan")
        ):
            self.assertEqual(
                library.refresh_metadata(self.home, self.source, True), (0, 1)
            )
        self.assertEqual(path.read_text(), payload)
        self.scan()
        self.source.rename(self.base / "offline")
        with closing(library.connect(self.home)) as db:
            self.assertEqual(len(app.browse(db, "eevee", "Egg parts")["projects"]), 1)
            detail = library.describe(
                db.execute("SELECT * FROM projects").fetchone(), True
            )
        self.assertEqual(
            (detail["title"], detail["tags"], detail["notes"], detail["coverPath"]),
            ("Egg parts", ["Eevee"], "Private print note", "Photos/Separate parts.jpg"),
        )
        self.assertNotIn("pokeprints.json", [f["path"] for f in detail["files"]])
        (self.base / "offline").rename(self.source)
        path.write_text("{broken")
        with self.assertRaisesRegex(ValueError, "pokeprints.json"):
            library.refresh_metadata(self.home, self.source)
        self.assertEqual(library.describe(self.rows()[0])["title"], "Egg parts")
        path.write_text(r'{"notes":"\ud800"}')
        with self.assertRaisesRegex(ValueError, "pokeprints.json"):
            library.refresh_metadata(self.home, self.source)
        self.assertEqual(library.describe(self.rows()[0])["title"], "Egg parts")
        path.write_text('{"pokemon":[]}')
        library.refresh_metadata(self.home, self.source)
        reverted = library.describe(self.rows()[0])
        self.assertEqual(
            (reverted["title"], reverted["tags"]), ("Earlier correction", [])
        )

    @unittest.skipUnless(sys.platform == "darwin", "macOS volume capability")
    def test_share_without_exclusive_rename_preserves_sidecars_and_recovery_draft(self):
        import os

        import metadata

        directory = self.base / "smb"
        directory.mkdir()
        sidecar = directory / metadata.FILENAME
        template = {"title": "My edit"}
        with (
            patch("metadata.ctypes.CDLL") as libc,
            patch("metadata.ctypes.get_errno", return_value=errno.ENOTSUP),
        ):
            rename = libc.return_value.renameatx_np
            rename.return_value = -1
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            self.addCleanup(os.close, fd)
            self.assertTrue(metadata.initialize_metadata(fd, template))
            self.assertEqual(json.loads(sidecar.read_text()), template)
            self.assertEqual(list(directory.glob("*.tmp")), [])
            sidecar.unlink()

            def competing_writer(*_):
                sidecar.write_text('{"notes":"Hand edit"}')
                return -1

            rename.side_effect = competing_writer
            self.assertFalse(metadata.initialize_metadata(fd, template))
            self.assertEqual(sidecar.read_text(), '{"notes":"Hand edit"}')
            sidecar.unlink()
            rename.side_effect = None
            with (
                patch(
                    "metadata.os.fsync",
                    side_effect=[None, OSError(errno.EIO, "share disconnected")],
                ),
                self.assertRaisesRegex(OSError, "complete draft"),
            ):
                metadata.initialize_metadata(fd, template)
            (draft,) = directory.glob(".pokeprints-*.tmp")
            self.assertEqual(json.loads(draft.read_text()), template)

    @unittest.skipUnless(sys.platform == "darwin", "macOS volume capability")
    def test_smb_lost_create_reply_keeps_complete_recovery_draft(self):
        import os

        self.scan()
        (row,) = self.rows()
        directory = self.source / row["folder"]
        with closing(library.connect(self.home)) as db, db:
            db.execute("UPDATE projects SET title='Saved title'")
        real_open = os.open

        def lose_create_reply(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            if path == "pokeprints.json" and flags & os.O_CREAT:
                os.close(fd)
                raise OSError(errno.EIO, "Lost create reply")
            return fd

        with (
            patch("metadata.ctypes.CDLL") as libc,
            patch("metadata.ctypes.get_errno", return_value=errno.ENOTSUP),
            patch("metadata.os.open", side_effect=lose_create_reply),
            self.assertRaises(OSError) as failure,
        ):
            libc.return_value.renameatx_np.return_value = -1
            library.refresh_metadata(self.home, self.source, True)

        sidecar = directory / "pokeprints.json"
        self.assertEqual(sidecar.read_bytes(), b"")
        (draft,) = directory.glob(".pokeprints-*.tmp")
        self.assertEqual(json.loads(draft.read_bytes())["title"], "Saved title")
        self.assertEqual(failure.exception.errno, errno.EIO)
        self.assertEqual(failure.exception.filename, str(sidecar))
        self.assertIn(draft.name, str(failure.exception))
        self.assertEqual(
            json.loads(self.rows()[0]["metadata"]), {"title": "Saved title"}
        )

    def test_disconnect_preserves_metadata_recovery_message_and_reservation(self):
        import os

        self.scan()
        (row,) = self.rows()
        directory = self.source / row["folder"]
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        with closing(library.connect(self.home)) as db:
            db.execute("UPDATE projects SET title='Saved'")
            db.commit()
            with (
                patch.object(
                    library,
                    "initialize_metadata",
                    side_effect=OSError(
                        errno.ENOSPC, "Check the complete draft .pokeprints-test.tmp"
                    ),
                ),
                patch(
                    "library.os.stat", side_effect=OSError(errno.EIO, "Disconnected")
                ),
                self.assertRaises(OSError) as error,
            ):
                library.initialize_project(db, directory, fd, row["id"])
            self.assertEqual(error.exception.errno, errno.ENOSPC)
            self.assertEqual(str(error.exception).count("[Errno "), 1)
            self.assertEqual(
                error.exception.filename, str(directory / "pokeprints.json")
            )
            self.assertIn(".pokeprints-test.tmp", str(error.exception))
            self.assertEqual(
                json.loads(db.execute("SELECT metadata FROM projects").fetchone()[0]),
                {"title": "Saved"},
            )

    def test_slicer_original_actions_and_project_card_summary(self):
        project = self.source / "January 2026/Togepi Egg Display"
        for name in ("Supported.CHITUBOX", "Scene.LYS", "Unrelated.command"):
            (project / name).write_bytes(b"test")
        photos = project / "Photos"
        (photos / "Cover.jpg").rename(photos / "clay.jpg")
        (photos / "Separate parts.jpg").rename(photos / "color 1.jpg")
        self.scan()
        (row,) = self.rows()
        detail = library.describe(row, True)
        self.assertEqual(detail["stlCount"], 2)
        self.assertEqual(detail["coverPath"], "Photos/color 1.jpg")
        allowed = {f["path"] for f in detail["files"] if f["canOpen"]}
        self.assertTrue({"Supported.CHITUBOX", "Scene.LYS"} <= allowed)
        self.assertNotIn("Unrelated.command", allowed)
        with (
            self.serve() as port,
            closing(HTTPConnection("127.0.0.1", port)) as client,
            patch("app.sys.platform", "darwin"),
            patch("app.subprocess.run") as opener,
        ):
            for name, expected in (
                ("Supported.CHITUBOX", 200),
                ("Scene.LYS", 200),
                ("Unrelated.command", 400),
            ):
                client.request(
                    "POST",
                    "/api/projects/" + row["id"] + "/open",
                    json.dumps({"path": name}),
                    {
                        "Origin": f"http://127.0.0.1:{port}",
                        "Content-Type": "application/json",
                    },
                )
                response = client.getresponse()
                self.assertEqual(response.status, expected)
                response.read()
            self.assertEqual(
                [call.args[0] for call in opener.call_args_list],
                [
                    ["/usr/bin/open", str(project / name)]
                    for name in ("Supported.CHITUBOX", "Scene.LYS")
                ],
            )

    def test_init_checks_all_inventory_paths_before_creating_templates(self):
        first = self.source / "January 2026/Togepi Egg Display"
        second = first.with_name("Zoroark")
        shutil.copytree(first, second)
        self.scan()
        (second / "pokeprints.json").write_text(
            '{"photos":{"missing.jpg":{"category":"Clay"}}}'
        )
        with self.assertRaisesRegex(ValueError, "missing.jpg"):
            library.refresh_metadata(self.home, self.source, initialize=True)
        self.assertFalse((first / "pokeprints.json").exists())
        self.assertTrue(all(row["metadata"] is None for row in self.rows()))

    def test_interrupted_metadata_init_can_be_retried(self):
        self.scan()
        directory = self.source / self.rows()[0]["folder"]
        with (
            patch("metadata.os.fsync", side_effect=OSError(errno.ENOSPC, "disk full")),
            self.assertRaises(OSError),
        ):
            library.refresh_metadata(self.home, self.source, True)
        self.assertFalse((directory / "pokeprints.json").exists())
        self.assertEqual(list(directory.glob(".pokeprints-*.tmp")), [])
        self.assertEqual(library.refresh_metadata(self.home, self.source, True), (1, 1))
        self.assertIn("notes", json.loads((directory / "pokeprints.json").read_text()))

    def test_metadata_initialization_refuses_a_replaced_project(self):
        self.scan()
        (row,) = self.rows()
        directory = self.source / row["folder"]
        directory.rename(self.base / "old")
        directory.mkdir()
        with self.assertRaisesRegex(ValueError, "moved or changed"):
            library.refresh_metadata(self.home, self.source, True)
        self.assertEqual(list(directory.iterdir()), [])

    def test_refresh_keeps_correction_if_project_moves_during_read(self):
        self.scan()
        directory = self.source / self.rows()[0]["folder"]
        (directory / "pokeprints.json").write_text('{"title":"Saved"}')
        library.refresh_metadata(self.home, self.source)

        def move(path, fd, files):
            path.rename(self.base / "moved")
            path.mkdir()

        with (
            patch.object(library, "read_metadata", side_effect=move),
            self.assertRaisesRegex(ValueError, "moved or changed"),
        ):
            library.refresh_metadata(self.home, self.source)
        self.assertEqual(library.describe(self.rows()[0])["title"], "Saved")

    def test_init_checks_all_folders_before_writing_templates(self):
        first = self.source / "January 2026/Togepi Egg Display"
        second = first.with_name("Zoroark")
        shutil.copytree(first, second)
        self.scan()
        second.rename(self.base / "moved")
        second.mkdir()
        with self.assertRaisesRegex(ValueError, "moved or changed"):
            library.refresh_metadata(self.home, self.source, True)
        self.assertFalse((first / "pokeprints.json").exists())
        self.assertFalse((second / "pokeprints.json").exists())

    def test_edit_cannot_succeed_under_an_older_initialization_template(self):
        self.scan()
        row = self.rows()[0]
        with closing(library.connect(self.home)) as db, db:
            db.execute("UPDATE projects SET title='First'")
        paused, resume = threading.Event(), threading.Event()
        initialize = library.initialize_metadata

        def wait_for_edit(fd, project):
            paused.set()
            if not resume.wait(5):
                raise RuntimeError("Initialization timed out")
            return initialize(fd, project)

        with self.serve() as port, ThreadPoolExecutor(2) as pool:

            def edit():
                with closing(HTTPConnection("127.0.0.1", port)) as client:
                    client.request(
                        "POST",
                        "/api/projects/" + row["id"] + "/edit",
                        '{"title":"Second"}',
                        {
                            "Origin": f"http://127.0.0.1:{port}",
                            "Content-Type": "application/json",
                        },
                    )
                    return client.getresponse().status

            with patch.object(
                library, "initialize_metadata", side_effect=wait_for_edit
            ):
                init = pool.submit(
                    library.refresh_metadata, self.home, self.source, True
                )
                self.assertTrue(paused.wait(5))
                result = pool.submit(edit)
                try:
                    self.assertEqual(result.result(timeout=3), 409)
                finally:
                    resume.set()
                self.assertEqual(init.result(), (1, 1))
                self.assertEqual(result.result(), 409)
        self.assertEqual(library.describe(self.rows()[0])["title"], "First")

    def test_later_init_failure_keeps_published_fields_protected(self):
        first = self.source / "January 2026/Togepi Egg Display"
        shutil.copytree(first, first.with_name("Zoroark"))
        self.scan()
        with closing(library.connect(self.home)) as db, db:
            db.execute("UPDATE projects SET title='Saved'")
        original = library.initialize_metadata
        attempts = []

        def fail_second(fd, template):
            attempts.append(True)
            if len(attempts) == 2:
                raise OSError(errno.ENOSPC, "full")
            return original(fd, template)

        with (
            patch.object(library, "initialize_metadata", side_effect=fail_second),
            self.assertRaises(OSError),
        ):
            library.refresh_metadata(self.home, self.source, True)
        rows = self.rows()
        published = next(
            row
            for row in rows
            if (self.source / row["folder"] / "pokeprints.json").exists()
        )
        other = next(row for row in rows if row["id"] != published["id"])
        self.assertIsNone(other["metadata"])
        with self.serve() as port, closing(HTTPConnection("127.0.0.1", port)) as client:
            for row, status in [(published, 409), (other, 200)]:
                client.request(
                    "POST",
                    "/api/projects/" + row["id"] + "/edit",
                    '{"title":"New title"}',
                    {
                        "Origin": f"http://127.0.0.1:{port}",
                        "Content-Type": "application/json",
                    },
                )
                response = client.getresponse()
                self.assertEqual(response.status, status)
                response.read()
        self.assertEqual(library.refresh_metadata(self.home, self.source, True), (1, 2))
        self.assertEqual(
            {library.describe(row)["title"] for row in self.rows()},
            {"Saved", "New title"},
        )

    @unittest.skipUnless(sys.platform == "darwin", "uses directory birth time")
    def test_uniform_remount_keeps_project_id_and_rejects_a_content_mismatch(self):
        self.scan()
        row = self.rows()[0]
        files = json.loads(row["files"])
        for f in files:
            f["signature"][0] = (f["signature"][0] - 987) % (1 << 64)
        inode, birth = row["identity"].split(":")
        shifted = f"{(int(inode) - 987) % (1 << 64)}:{birth}"

        def remount():
            with closing(library.connect(self.home)) as db, db:
                db.execute(
                    "UPDATE projects SET identity=?, files=?, title='My title'",
                    (shifted, json.dumps(files)),
                )

        remount()
        (self.source / row["folder"] / "added.txt").write_text("new")
        _, warnings = self.scan()
        self.assertTrue(any("Verified after drive remount" in w for w in warnings))
        (same,) = self.rows()
        self.assertEqual((same["id"], same["title"]), (row["id"], "My title"))
        remount()
        path = self.source / row["folder"] / files[0]["path"]
        original = path.stat()
        data = path.read_bytes()
        path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        library.os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        _, warnings = self.scan()
        self.assertTrue(any("retained separately" in w for w in warnings))
        previous = next(r for r in self.rows() if r["id"] == row["id"])
        self.assertTrue(previous["missing"])
        self.assertEqual(previous["title"], "My title")
        self.assertIsNone(next(r for r in self.rows() if not r["missing"])["title"])

    @unittest.skipUnless(sys.platform == "darwin", "uses directory birth time")
    def test_remount_requires_a_previously_hashed_file(self):
        directory = self.source / "January 2026/Togepi Egg Display"
        shutil.rmtree(directory)
        directory.mkdir()
        (directory / "only.3mf").write_bytes(b"part")
        self.scan()
        (row,) = self.rows()
        files = json.loads(row["files"])
        self.assertIsNone(files[0]["asset"])
        files[0]["signature"][0] -= 1
        ino, birth = row["identity"].split(":")
        with closing(library.connect(self.home)) as db, db:
            db.execute(
                "UPDATE projects SET identity=?,files=?",
                (f"{int(ino) - 1}:{birth}", json.dumps(files)),
            )
        _, warnings = self.scan()
        self.assertTrue(any("retained separately" in w for w in warnings))
        self.assertTrue(next(r for r in self.rows() if r["id"] == row["id"])["missing"])

    def test_sidecar_excluded_from_old_and_new_file_lists(self):
        directory = self.source / "January 2026/Togepi Egg Display"
        (directory / "PokePrints.json").write_text('{"notes":"Private"}')
        self.scan()
        row = self.rows()[0]
        files = json.loads(row["files"])
        self.assertFalse(any(f["path"].lower() == "pokeprints.json" for f in files))
        row["files"] = json.dumps(files + [dict(files[0], path="PokePrints.json")])
        self.assertEqual(len(library.describe(row, True)["files"]), len(files))

    def test_reload_explains_disconnected_drive_and_moved_project(self):
        self.scan()
        row = self.rows()[0]
        folder = self.source / row["folder"]
        with self.serve() as port, closing(HTTPConnection("127.0.0.1", port)) as client:
            for path, message in ((self.source, "Reconnect"), (folder, "Rescan")):
                target = self.base / "disconnected"
                path.rename(target)
                client.request(
                    "POST",
                    "/api/projects/" + row["id"] + "/metadata",
                    "{}",
                    {
                        "Origin": f"http://127.0.0.1:{port}",
                        "Content-Type": "application/json",
                    },
                )
                response = client.getresponse()
                self.assertEqual(response.status, 409)
                self.assertIn(message, json.load(response)["error"])
                target.rename(path)

    def test_hand_edited_metadata_reports_typos_and_normalizes_photo_path(self):
        self.scan()
        directory = self.source / self.rows()[0]["folder"]
        sidecar = directory / "pokeprints.json"
        sidecar.write_text('{"note":"Typo"}')
        with self.assertRaisesRegex(
            ValueError, "pokeprints.json.*unknown fields.*note"
        ):
            library.refresh_metadata(self.home, self.source)
        sidecar.write_text('{"cover":"./Photos/Separate parts.jpg"}')
        library.refresh_metadata(self.home, self.source)
        detail = library.describe(self.rows()[0], True)
        self.assertEqual(detail["chosenCover"], detail["coverPath"])
        sidecar.unlink()
        sidecar.mkdir()
        with self.assertRaisesRegex(ValueError, "pokeprints.json.*regular file"):
            library.refresh_metadata(self.home, self.source)

    def test_reload_metadata_via_project_editor(self):
        self.scan()
        (row,) = self.rows()
        (self.source / row["folder"] / "pokeprints.json").write_text(
            '{"title":"My title","pokemon":[]}'
        )
        with self.serve() as port, closing(HTTPConnection("127.0.0.1", port)) as client:
            endpoint = "/api/projects/" + row["id"]
            headers = {
                "Origin": f"http://127.0.0.1:{port}",
                "Content-Type": "application/json",
            }
            with library.inventory_lock(self.home):
                client.request("POST", endpoint + "/metadata", "{}", headers)
                response = client.getresponse()
                self.assertEqual(response.status, 409)
                self.assertIn("running", json.load(response)["error"])
            for action, payload, expected in [
                ("metadata", {}, 200),
                ("edit", {"title": "Ignored"}, 409),
                ("edit", {"cover": ""}, 200),
            ]:
                client.request(
                    "POST", endpoint + "/" + action, json.dumps(payload), headers
                )
                response = client.getresponse()
                self.assertEqual(response.status, expected)
                response.read()
            client.request("GET", endpoint + "?cached=1")
            detail = json.load(client.getresponse())
            self.assertEqual((detail["title"], detail["tags"]), ("My title", []))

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
