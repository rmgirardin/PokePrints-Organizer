"""Build a portable photo gallery from one completed local catalog inventory."""

import fcntl
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import closing
from pathlib import Path

from library import HERE, PHOTO, describe, matcher, pokedex, species_groups, words

MOUNT = "/tools/pokeprints/"
TEMPLATES = HERE / "gallery"


def export_photo(asset, photos):
    with tempfile.TemporaryDirectory(dir=photos) as tmp:
        output = Path(tmp) / "preview.jpg"
        result = subprocess.run(
            [
                "/usr/bin/osascript",
                "-l",
                "JavaScript",
                str(TEMPLATES / "photo.js"),
                str(asset),
                str(output),
            ],
            check=False,
            capture_output=True,
            timeout=45,
        )
        if result.returncode or not output.is_file():
            raise ValueError(
                "A cached photo could not be decoded. The gallery was not exported."
            )
        key = hashlib.sha256(output.read_bytes()).hexdigest()
        output.replace(photos / f"{key}.jpg")
        return key


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def public_project(project, images):
    # Build the published schema explicitly. Local describe() includes private data.
    def public_file(f):
        result = {k: f[k] for k in ("path", "size", "stale") if k in f}
        if f["mime"] in PHOTO.values() and f["asset"] in images:
            result.update(mime="image/jpeg", asset=images[f["asset"]])
        elif f["mime"] == "model/stl":
            result["mime"] = "model/stl"
        return result

    result = {k: project[k] for k in (
        "id", "title", "member", "collection", "tags", "fileCount", "stlCount",
        "coverPath", "joint", "sharedPaths",
    ) if k in project}
    result["cover"] = images.get(project["cover"])
    for key in ("files", "sharedPhotos"):
        result[key] = [public_file(f) for f in project[key]]
    result["members"] = [
        {k: m[k] for k in ("key", "title", "speciesKeys")} for m in project["members"]
    ]
    result["photos"] = {
        path: {k: info[k] for k in ("category", "pokemon") if k in info}
        for path, info in project["photos"].items()
    }
    return result


def export_gallery(home, previous=None):
    db_path = home / "catalog.sqlite3"
    if not db_path.is_file():
        raise ValueError("Scan a source before exporting a gallery.")
    snapshots = home / "gallery-snapshots"
    snapshots.mkdir(exist_ok=True)
    snapshot = snapshots / str(uuid.uuid4())
    # Hold the scanner's shared lock while reading its immutable previews.
    with (
        (home / "scan.lock").open("a") as lock,
        tempfile.TemporaryDirectory(dir=snapshots) as tmp,
    ):
        fcntl.flock(lock, fcntl.LOCK_SH)
        stage = Path(tmp) / "snapshot"
        site = stage / "public" / "tools" / "pokeprints"
        photos = site / "photos"
        photos.mkdir(parents=True)
        web = HERE / "web"
        shell = (web / "index.html").read_text().replace('<base href="/">', f'<base href="{MOUNT}">')
        (site / "index.html").write_text(shell)
        entries, images, groups, paths = [], {}, {}, []
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT * FROM projects WHERE missing=0 ORDER BY folder"):
                parent = describe(row, True)
                single_card = parent["joint"] or len(parent["tags"]) == 1
                for member in [None, *(m["key"] for m in parent["members"])]:
                    if member is not None and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", member):
                        raise ValueError("Invalid collection member in snapshot.")
                    project = describe(row, True, member) if member else parent
                    for f in project["files"] + project["sharedPhotos"]:
                        key = f["asset"]
                        if key and f["mime"] in PHOTO.values() and key not in images:
                            if not re.fullmatch("[0-9a-f]{64}", key):
                                raise ValueError("Invalid cached photo reference.")
                            images[key] = export_photo(home / "assets" / key, photos)
                    detail = public_project(project, images)
                    path = str(uuid.UUID(project["id"])) + ("/" + member if member else "")
                    paths.append(path)
                    directory = site / "projects" / path
                    directory.mkdir(parents=True, exist_ok=True)
                    (directory / "index.html").write_text(shell)
                    write_json(directory / "project.json", detail)
                    if parent["members"] and bool(member) == single_card:
                        continue
                    labels = species_groups(project["tags"])
                    for key, label in labels.items():
                        number, name = pokedex().get(key, (None, label))
                        groups[key] = {"key": key, "name": name, "number": number}
                    entry = {k: detail[k] for k in (
                        "id", "member", "title", "collection", "fileCount", "stlCount", "cover",
                    ) if k in detail}
                    variants = [m["title"] for m in parent["members"]] if single_card else []
                    entry.update(groups=list(labels), search=words(" ".join([
                        parent["title"], project["title"], *project["tags"], *labels.values(), *variants,
                    ])))
                    entries.append(entry)
        aliases = {alias: words(label) for alias, label in matcher()[1].items()
                   if words(label) in groups and alias != words(label)}
        write_json(site / "catalog.json", {
            "entries": entries, "groups": sorted(groups.values(), key=lambda g: (not g["key"], g["name"].casefold())),
            "aliases": aliases, "paths": paths,
        })
        current_photos = sorted(set(images.values()))
        (stage / "photos.json").write_text(json.dumps(current_photos))
        # An already-open page from the previous release can finish loading its photos.
        if previous:
            prior = snapshots / str(uuid.UUID(previous))
            for key in json.loads((prior / "photos.json").read_text()):
                if not re.fullmatch("[0-9a-f]{64}", key):
                    raise ValueError("Invalid previous snapshot.")
                file = photos / f"{key}.jpg"
                if not file.exists():
                    shutil.copyfile(
                        prior / "public/tools/pokeprints/photos" / file.name, file
                    )
                    if hashlib.sha256(file.read_bytes()).hexdigest() != key:
                        raise ValueError("Previous snapshot photo is incomplete.")
        for name in ("app.js", "snapshot-data.js", "style.css", "pokemon-icons.webp"):
            shutil.copyfile(web / name, site / name)
        shutil.copyfile(TEMPLATES / "switch.js", site / "switch.js")
        shutil.copyfile(TEMPLATES / "_headers", stage / "public/_headers")
        shutil.copyfile(TEMPLATES / "wrangler.jsonc", stage / "wrangler.jsonc")
        stage.rename(snapshot)
    return snapshot
