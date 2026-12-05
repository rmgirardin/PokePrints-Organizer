"""Build a portable photo gallery from one completed local catalog inventory."""

import fcntl
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
from contextlib import closing
from html import escape
from pathlib import Path

from library import HERE, PHOTO, describe, matcher, species_groups, words

MOUNT = "/tools/pokeprints/"
TEMPLATES = HERE / "gallery"


def page(title, content):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>{escape(title)} · PokePrints</title>
<link rel="stylesheet" href="{MOUNT}style.css"><script defer src="{MOUNT}browse.js"></script>
<script defer src="{MOUNT}switch.js"></script>
</head><body><header><a class="brand" href="{MOUNT}"><span class="mark" aria-hidden="true"></span>PokePrints</a>
<span>Photo catalog</span></header><main>{content}</main></body></html>"""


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


def photo_tag(key, description, lazy=True):
    loading = ' loading="lazy"' if lazy else ""
    return f'<img src="{MOUNT}photos/{key}.jpg" alt="{escape(description)}"{loading}>'


def render_project(data, photos, groups):
    project_id = str(uuid.UUID(data["id"]))
    title = escape(data["title"])
    tags = escape(" · ".join(data["tags"]))
    files = data["files"]
    # The local describe() result also contains private fields. Emit only the fields used below.
    counts = f"{len(files)} file" + ("" if len(files) == 1 else "s")
    meta = " · ".join(filter(None, (tags, counts)))
    photo_list = [
        f for f in files if f["asset"] in photos and f["mime"] in PHOTO.values()
    ]
    photo_list.sort(key=lambda f: f["path"] != data["coverPath"])
    url = f"{MOUNT}projects/{project_id}/"
    cover = (
        photo_tag(photos[photo_list[0]["asset"]], "")
        if photo_list
        else '<span class="empty-cover">No cover photo</span>'
    )
    group_keys = escape(json.dumps(list(groups)))
    card = f'<a class="card" data-pokemon="{group_keys}" href="{url}">{cover}<div class="card-body"><strong>{title}</strong><p class="meta">{meta}</p></div></a>'
    figures = []
    for index, f in enumerate(photo_list):
        image = photo_tag(photos[f["asset"]], f["path"], lazy=index > 0)
        caption = escape(f["path"]) + (
            " · Last saved preview" if f.get("stale") else ""
        )
        figures.append(
            f'<figure>{image}<figcaption class="meta">{caption}</figcaption></figure>'
        )
    inventory = "".join(
        f'<li class="file"><span>{escape(f["path"])}</span><small>{f["size"]:,} bytes</small></li>'
        for f in files
    )
    body = f"""<a class="back" href="{MOUNT}">← Print library</a><h1>{title}</h1>
<p class="meta">{meta}</p><p class="meta" id="handoff" hidden><a target="_blank" rel="noopener noreferrer"
href="http://127.0.0.1:8765/projects/{project_id}#parts">Open on this Mac</a> · Requires the local catalog to be running.</p>
{"".join(figures) or "<p>No cached photos.</p>"}
<details><summary>Files ({len(files)})</summary><ul>{inventory}</ul></details>"""
    return card, page(data["title"], body)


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
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            projects = [
                describe(row, True)
                for row in db.execute("SELECT * FROM projects WHERE missing=0")
            ]
        cards, images, groups = [], {}, {}
        for project in sorted(projects, key=lambda p: (p["title"].casefold(), p["id"])):
            for f in project["files"]:
                key = f["asset"]
                if key and f["mime"] in PHOTO.values() and key not in images:
                    if not re.fullmatch("[0-9a-f]{64}", key):
                        raise ValueError("Invalid cached photo reference.")
                    images[key] = export_photo(home / "assets" / key, photos)
            labels = species_groups(project["tags"])
            groups.update(labels)
            card, detail = render_project(project, images, labels)
            cards.append(card)
            directory = site / "projects" / str(uuid.UUID(project["id"]))
            directory.mkdir(parents=True)
            (directory / "index.html").write_text(detail)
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
        date = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        aliases = {
            alias: key
            for alias, label in matcher()[1].items()
            if (key := words(label)) in groups and alias != key
        }
        sorted_groups = sorted(
            groups.items(), key=lambda item: (not item[0], item[1].casefold())
        )
        options = "".join(
            f'<option value="{escape(key)}">{escape(label)}</option>'
            for key, label in sorted_groups
        )
        body = f"""<div class="heading"><h1>Print library</h1>
<select id="pokemon" data-aliases="{escape(json.dumps(aliases))}" aria-label="Filter by Pokémon"><option>All Pokémon</option>{options}</select>
<input id="search" type="search"
aria-label="Search projects or Pokémon" placeholder="Search projects or Pokémon"></div>
<p class="meta">Snapshot · {date}</p><div class="cards">{"".join(cards)}</div>
<p id="no-matches" hidden>No matching projects.</p>"""
        if not cards:
            body += "<p>No projects in this snapshot.</p>"
        (site / "index.html").write_text(page("Print library", body))
        shutil.copyfile(HERE / "web/style.css", site / "style.css")
        with (site / "style.css").open("a") as css:
            css.write(
                "\nfigure{margin:1.5rem 0}figure img{display:block;max-width:100%;max-height:75vh;object-fit:contain}ul{padding-left:0}details{margin-top:1.5rem}\n"
            )
        shutil.copyfile(TEMPLATES / "browse.js", site / "browse.js")
        shutil.copyfile(TEMPLATES / "switch.js", site / "switch.js")
        shutil.copyfile(TEMPLATES / "_headers", stage / "public/_headers")
        shutil.copyfile(TEMPLATES / "wrangler.jsonc", stage / "wrangler.jsonc")
        stage.rename(snapshot)
    return snapshot
