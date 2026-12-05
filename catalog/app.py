"""Run the PokePrints local catalog on the Mac."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from library import (
    HERE,
    OPENABLE,
    PHOTO,
    MetadataSourceUnavailable,
    canonical_species,
    connect,
    describe,
    fingerprint,
    online,
    pokedex,
    project_files,
    project_labels,
    refresh_metadata,
    root_identity,
    scan,
    species_groups,
    words,
)
from snapshot import export_gallery

DEFAULT_HOME = Path.home() / "Library/Application Support/PokePrints"
NAS_VOLUME = Path("/Volumes/PhotoVault")
GALLERY_ORIGIN = "https://girard.in"
NAS_PROBE = threading.Lock()
SAMPLE = HERE / "sample"
# Fixed lanes bound converter processes and give identical photo keys the same lock.
THUMBNAIL_LOCKS = tuple(threading.Lock() for _ in range(4))
STATIC = {
    "/switch.js": ("gallery/switch.js", "text/javascript"),
    "/": ("web/index.html", "text/html; charset=utf-8"),
    "/app.js": ("web/app.js", "text/javascript"),
    "/viewer.js": ("web/viewer.js", "text/javascript"),
    "/style.css": ("web/style.css", "text/css"),
    "/pokemon-icons.webp": ("web/pokemon-icons.webp", "image/webp"),
}
for filename in (
    "build/three.module.js",
    "build/three.core.js",
    "examples/jsm/loaders/STLLoader.js",
    "examples/jsm/controls/OrbitControls.js",
):
    STATIC["/vendor/" + Path(filename).name] = (
        "node_modules/three/" + filename,
        "text/javascript",
    )


def browse(db, group, query):
    groups = {}
    projects = []
    if group:
        group = words(canonical_species(group)) or group
    group_name = group or "Unassigned"
    terms = {words(query), words(canonical_species(query))} - {""}
    for row in db.execute(
        "SELECT id, folder, title, tags, detected, metadata FROM projects ORDER BY folder"
    ):
        title, tags, metadata = project_labels(row)
        members = metadata.get("members", {})
        entries = [(k, m["title"], m["pokemon"]) for k, m in members.items()]
        variant_titles = []
        if entries and (len(tags) == 1 or metadata.get("joint")):
            variant_titles = [entry[1] for entry in entries]
            entries = []
        full_row = None
        for key, entry_title, entry_tags in entries or [(None, title, tags)]:
            labels = species_groups(entry_tags)
            if group is not None and group in labels:
                group_name = pokedex().get(group, (None, labels[group]))[1]
            if terms:
                searchable = words(
                    " ".join(
                        [
                            row["folder"],
                            title,
                            entry_title,
                            *entry_tags,
                            *variant_titles,
                            *labels.values(),
                            *metadata.get("keywords", []),
                        ]
                    )
                )
                if not any(term in searchable for term in terms):
                    continue
            if group is not None:
                if group in labels:
                    if full_row is None:
                        full_row = db.execute(
                            "SELECT * FROM projects WHERE id=?", (row["id"],)
                        ).fetchone()
                    projects.append(describe(full_row, member=key))
                continue
            for species_key, tag in labels.items():
                number, name = pokedex().get(species_key, (None, tag))
                entry = groups.setdefault(
                    species_key,
                    {"key": species_key, "name": name, "number": number, "count": 0},
                )
                entry["count"] += 1
    if group is not None:
        return {"name": group_name, "projects": projects}
    return {
        "groups": sorted(
            groups.values(), key=lambda g: (not g["key"], g["name"].casefold())
        ),
        "sources": [
            {
                "root": r["root"],
                "scanned": r["scanned"],
                "warnings": json.loads(r["warnings"]),
            }
            for r in db.execute("SELECT root, scanned, warnings FROM sources")
        ],
    }


def nas_available(db, project_id=None, member=None):
    if project_id is None:
        if member is not None:
            return False
        sources = db.execute("SELECT root, identity FROM sources")
    else:
        sources = db.execute(
            "SELECT s.root, s.identity, p.metadata FROM sources s JOIN projects p ON p.root=s.root "
            "WHERE p.id=? AND p.missing=0",
            (project_id,),
        )
    return any(
        Path(source["root"]).is_relative_to(NAS_VOLUME)
        and (member is None or member in json.loads(source["metadata"] or "{}").get("members", {}))
        and online(source)
        for source in sources
    )


def thumbnail(home, key):
    directory = home / "thumbnails"
    thumb = directory / (key + ".jpg")
    if thumb.is_file():
        return thumb
    lock = THUMBNAIL_LOCKS[int(key[:2], 16) % len(THUMBNAIL_LOCKS)]
    with lock:
        if thumb.is_file():
            return thumb
        original = home / "assets" / key
        if not original.is_file():
            raise FileNotFoundError("Photo unavailable.")
        directory.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            output = Path(tmp) / "thumb.jpg"
            subprocess.run(
                [
                    "/usr/bin/sips",
                    "-Z",
                    "320",
                    "-s",
                    "format",
                    "jpeg",
                    "-s",
                    "formatOptions",
                    "70",
                    str(original),
                    "--out",
                    str(output),
                ],
                capture_output=True,
                check=True,
                timeout=30,
            )
            output.replace(thumb)
            if not original.is_file():
                thumb.unlink(missing_ok=True)
                raise FileNotFoundError("Photo unavailable.")
        return thumb


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, payload, mime="application/json", headers=()):
        if mime == "application/json":
            payload = json.dumps(payload, ensure_ascii=False).encode()
        self.headers_for(status, mime, len(payload), "no-store", headers=headers)
        self.wfile.write(payload)

    def headers_for(self, status, mime, size, cache_policy, etag=None, headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Type", mime)
        if size is not None:
            self.send_header("Content-Length", str(size))
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache_policy)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.response_started = True
        self.end_headers()

    def send_file(self, path, mime, policy):
        with path.open("rb") as source:
            st = os.fstat(source.fileno())
            etag = None
            if policy == "no-cache":
                etag = f'W/"{st.st_ino:x}-{st.st_mtime_ns:x}-{st.st_size:x}"'
                validators = self.headers.get("If-None-Match", "").split(",")
                if any(v.strip() in (etag, etag[2:], "*") for v in validators):
                    return self.headers_for(304, mime, None, policy, etag)
            self.headers_for(200, mime, st.st_size, policy, etag)
            shutil.copyfileobj(source, self.wfile)

    def dispatch(self, post):
        host = self.headers.get("Host")
        port = self.server.server_port
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return self.respond(403, {"error": "Unexpected local host."})
        url = urlsplit(self.path)
        path = url.path
        params = parse_qs(url.query, keep_blank_values=True)
        if post and (
            self.headers.get("Origin") != "http://" + host
            or self.headers.get_content_type() != "application/json"
        ):
            return self.respond(
                403, {"error": "Use the local catalog for this action."}
            )
        if not post and path == "/api/gallery-ready":
            origin = self.headers.get("Origin")
            if origin is not None and origin not in {GALLERY_ORIGIN, "http://" + host}:
                return self.respond(403, {"error": "Unexpected gallery origin."})
            headers = (("Access-Control-Allow-Origin", GALLERY_ORIGIN), ("Vary", "Origin"))
            ready = False
            if self.server.home == DEFAULT_HOME.resolve():
                # A browser timeout cannot cancel a filesystem call on a stalled mount.
                if not NAS_PROBE.acquire(timeout=0.1):
                    return self.respond(503, {"error": "Source check busy."}, headers=headers)
                try:
                    with closing(sqlite3.connect(self.server.home / "catalog.sqlite3")) as db:
                        db.row_factory = sqlite3.Row
                        ready = nas_available(
                            db, params.get("project", [None])[0], params.get("member", [None])[0]
                        )
                finally:
                    NAS_PROBE.release()
            return self.respond(200, {"ready": ready}, headers=headers)
        if not post and path == "/api/status":
            return self.respond(
                200,
                {
                    "application": "PokePrints",
                    "personal": self.server.home == DEFAULT_HOME.resolve(),
                },
            )
        if not post and (
            path in STATIC or re.fullmatch(r"/projects/[a-f0-9-]{36}", path)
        ):
            location, mime = STATIC.get(path, STATIC["/"])
            return self.send_file(HERE / location, mime, "no-cache")
        if not post and (
            match := re.fullmatch(r"/thumbnails/([0-9a-f]{64})\.jpg", path)
        ):
            return self.send_file(
                thumbnail(self.server.home, match[1]),
                "image/jpeg",
                "private, max-age=31536000, immutable",
            )
        if not post and (
            match := re.fullmatch(r"/assets/([0-9a-f]{64})/([a-z]+)", path)
        ):
            key, ext = match.groups()
            mime = PHOTO.get("." + ext) or (
                "application/octet-stream" if ext == "stl" else None
            )
            if mime:
                return self.send_file(
                    self.server.home / "assets" / key,
                    mime,
                    "no-store"
                    if ext == "stl"
                    else "private, max-age=31536000, immutable",
                )
        with closing(
            sqlite3.connect(self.server.home / "catalog.sqlite3", timeout=10)
        ) as db:
            db.row_factory = sqlite3.Row
            if not post and path == "/api/browse":
                return self.respond(
                    200,
                    browse(
                        db, params.get("pokemon", [None])[0], params.get("q", [""])[0]
                    ),
                )
            if not post and path == "/api/library":
                sources = [
                    {
                        "root": r["root"],
                        "online": online(r),
                        "scanned": r["scanned"],
                        "warnings": json.loads(r["warnings"]),
                    }
                    for r in db.execute("SELECT * FROM sources")
                ]
                projects = [
                    describe(r)
                    for r in db.execute("SELECT * FROM projects ORDER BY folder")
                ]
                return self.respond(200, {"projects": projects, "sources": sources})
            match = re.fullmatch(
                r"/api/projects/([0-9a-f-]{36})(?:/(edit|reveal|open|metadata))?", path
            )
            if not match or post != bool(match[2]):
                return self.respond(404, {"error": "Unknown catalog route."})
            row = db.execute(
                "SELECT * FROM projects WHERE id=?", (match[1],)
            ).fetchone()
            if not row:
                return self.respond(
                    404, {"error": "This project is absent from the local catalog."}
                )
            source = db.execute(
                "SELECT * FROM sources WHERE root=?", (row["root"],)
            ).fetchone()
            if not post:
                member = params.get("member", [None])[0]
                if member is not None and member not in project_labels(row)[2].get("members", {}):
                    return self.respond(404, {"error": "This collection member is absent."})
                data = describe(row, True, member)
                if "cached" not in params:
                    data["online"] = online(source)
                return self.respond(200, data)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                return self.respond(400, {"error": "Invalid action data."})
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                return self.respond(400, {"error": "Invalid action data."})
            if match[2] == "metadata":
                try:
                    refresh_metadata(
                        self.server.home, Path(row["root"]), project_id=row["id"]
                    )
                except MetadataSourceUnavailable as exc:
                    return self.respond(409, {"error": str(exc)})
                except BlockingIOError:
                    return self.respond(
                        409,
                        {
                            "error": "A scan or metadata refresh is running. Try again after it finishes."
                        },
                    )
                return self.respond(200, {"ok": True})
            files = project_files(row)
            if match[2] == "edit":
                db.execute("BEGIN IMMEDIATE")
                overrides = json.loads(
                    db.execute(
                        "SELECT metadata FROM projects WHERE id=?", (row["id"],)
                    ).fetchone()[0]
                    or "{}"
                )
                if any(
                    key in data and field in overrides
                    for key, field in (
                        ("title", "title"),
                        ("tags", "pokemon"),
                        ("cover", "cover"),
                    )
                ):
                    return self.respond(
                        409,
                        {
                            "error": "Edit this correction in pokeprints.json and refresh the metadata."
                        },
                    )
                changes = {}
                if "title" in data:
                    title = data["title"]
                    if (
                        not isinstance(title, str)
                        or not title.strip()
                        or len(title) > 512
                    ):
                        raise ValueError("Enter a project title.")
                    changes["title"] = title.strip()
                if "tags" in data:
                    tags = data["tags"]
                    if not isinstance(tags, list) or any(
                        not isinstance(s, str) or len(s) > 128 for s in tags
                    ):
                        raise ValueError("Enter species names separated by commas.")
                    changes["tags"] = json.dumps(
                        list(dict.fromkeys(s.strip() for s in tags if s.strip()))
                    )
                if "cover" in data:
                    cover = data["cover"]
                    if not isinstance(cover, str) or (
                        cover
                        and not any(
                            f["path"] == cover
                            and (f["mime"] or "").startswith("image/")
                            for f in files
                        )
                    ):
                        raise ValueError("Choose a photo from this project.")
                    changes["cover"] = cover or None
                if changes:
                    fields = ", ".join(key + "=?" for key in changes)
                    with db:
                        db.execute(
                            f"UPDATE projects SET {fields} WHERE id=?",
                            (*changes.values(), row["id"]),
                        )
                return self.respond(200, {"ok": True})
            item = next((f for f in files if f["path"] == data.get("path")), None)
            if not item or row["missing"] or not online(source):
                return self.respond(
                    409, {"error": "Reconnect the source and scan it again."}
                )
            original = Path(row["root"]) / row["folder"] / item["path"]
            if (
                (
                    row["identity"]
                    and root_identity(Path(row["root"]) / row["folder"])
                    != row["identity"]
                )
                or original.resolve(strict=True) != original
                or fingerprint(original.stat()) != item["signature"][:3]
            ):
                return self.respond(
                    409, {"error": "This file changed. Scan the source again."}
                )
            if sys.platform != "darwin":
                raise ValueError("Original file actions require macOS.")
            args = ["/usr/bin/open"]
            if match[2] == "reveal":
                args.append("-R")
            elif original.suffix.lower() not in OPENABLE:
                raise ValueError("Use Show in Finder for this file type.")
            subprocess.run([*args, str(original)], check=True, timeout=10)
            return self.respond(200, {"ok": True})

    def handle_request(self, post):
        self.response_started = False
        try:
            self.dispatch(post)
        except ConnectionError:
            self.close_connection = True
        except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
            if self.response_started:
                self.close_connection = True
            elif isinstance(exc, FileNotFoundError):
                self.respond(404, {"error": "File unavailable."})
            else:
                self.respond(400, {"error": str(exc)})

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Local catalog storage")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("scan", help="Inventory a read-only source")
    ingest.add_argument("source", type=Path)
    ingest.add_argument("--layout", required=True, choices=("monthly", "sorted"))
    metadata = commands.add_parser(
        "metadata", help="Refresh project metadata without scanning models"
    )
    metadata.add_argument("source", type=Path)
    metadata.add_argument(
        "--init",
        action="store_true",
        help="Create missing pokeprints.json files in known project folders",
    )
    gallery = commands.add_parser(
        "export-gallery", help="Build a standalone, read-only photo snapshot"
    )
    gallery.add_argument(
        "--previous",
        help="Also retain photos from this previously published snapshot ID",
    )
    for cmd in ("serve", "demo"):
        commands.add_parser(cmd).add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    default = (
        DEFAULT_HOME.with_name("PokePrints Demo")
        if args.command == "demo"
        else DEFAULT_HOME
    )
    home = (args.data_dir or default).expanduser().resolve()
    if args.command == "metadata":
        created, checked = refresh_metadata(home, args.source.expanduser(), args.init)
        print(f"Created {created} metadata files. Refreshed {checked} projects.")
        return
    if args.command == "export-gallery":
        print(export_gallery(home, args.previous))
        return
    if args.command in {"scan", "demo"}:
        root, layout = (
            (SAMPLE, "monthly")
            if args.command == "demo"
            else (args.source.expanduser(), args.layout)
        )
        count, warnings = scan(home, root, layout)
        print(f"Scanned {count} projects from {root}.", flush=True)
        for warning in warnings:
            print(warning, file=sys.stderr)
    if args.command in {"demo", "serve"}:
        if not (HERE / STATIC["/vendor/three.module.js"][0]).is_file():
            parser.exit(1, "Install the local viewer first: cd catalog && npm ci\n")
        connect(home).close()
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.home = home
            print(f"PokePrints: http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        pass
