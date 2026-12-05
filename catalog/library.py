"""Read-only discovery of print projects and a local, transactional catalog."""

import errno
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unicodedata
import uuid
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path

from metadata import (
    FILENAME,
    PHOTO_CATEGORIES,
    initialize_metadata,
    metadata_template,
    read_metadata,
)

HERE = Path(__file__).resolve().parent
PHOTO = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
}
MODELS = {".stl", ".3mf", ".obj", ".chitubox", ".lys"}
OPENABLE = PHOTO.keys() | MODELS | {".pdf", ".step", ".stp"}
MULTI = (
    "mr mime|mr rime|mime jr|type null|tapu koko|tapu lele|tapu bulu|tapu fini|"
    "great tusk|scream tail|brute bonnet|flutter mane|slither wing|sandy shocks|"
    "iron treads|iron bundle|iron hands|iron jugulis|iron moth|iron thorns|iron valiant|"
    "iron leaves|iron boulder|iron crown|roaring moon|walking wake|gouging fire|raging bolt"
)


def words(value):
    value = unicodedata.normalize(
        "NFKD", value.casefold().replace("♀", " f ").replace("♂", " m ")
    )
    value = (
        "".join(c for c in value if not unicodedata.combining(c))
        .replace("’", "")
        .replace("'", "")
    )
    return " ".join(re.findall(r"[a-z0-9]+", value))


@lru_cache(maxsize=1)
def pokedex():
    stream = (HERE.parent / "scripts/data/pokedex_token_stream.txt").read_text()
    names = re.findall(r"\b(?:" + MULTI + r")\b|\S+", stream)
    return {words(name): (i, name.title()) for i, name in enumerate(names, 1)}


@lru_cache(maxsize=1)
def matcher():
    data = HERE.parent / "scripts/data"
    labels = {key: name for key, (_, name) in pokedex().items()}
    # Local archive spellings and species without a numbered sprite in this sheet.
    labels.update(
        {
            "suicine": "Suicune",
            "deoxis": "Deoxys",
            "deoxysattack": "Deoxys",
            "browt": "Browt",
            "gecqua": "Gecqua",
            "pombon": "Pombon",
        }
    )
    for row in (data / "pokemon_aliases.tsv").read_text().splitlines():
        if row and not row.startswith("#"):
            alias, canonical = row.split("\t")
            labels[words(alias)] = canonical
    pattern = re.compile(
        r"\b(?:"
        + "|".join(map(re.escape, sorted(labels, key=len, reverse=True)))
        + r")\b"
    )
    return pattern, labels


def species(name):
    pattern, labels = matcher()
    return {labels[token] for token in pattern.findall(words(name))}


def canonical_species(name):
    return matcher()[1].get(words(name), name)


def species_groups(tags):
    return {words(tag) or tag: tag for tag in map(canonical_species, tags)} or {
        "": "Unassigned"
    }


def root_identity(path):
    return directory_identity(path.stat())


def directory_identity(st):
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError("Source must be a directory.")
    # macOS device numbers can change across mounts. Birth time and inode persist.
    birth = getattr(st, "st_birthtime", None)
    return f"{st.st_ino}:{birth if birth is not None else st.st_dev}"


def online(source):
    try:
        return root_identity(Path(source["root"])) == source["identity"]
    except (OSError, ValueError):
        return False


def connect(home):
    home.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(home / "catalog.sqlite3", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS sources (
                root TEXT PRIMARY KEY, identity TEXT NOT NULL, layout TEXT NOT NULL,
                scanned TEXT NOT NULL, warnings TEXT NOT NULL)""")
            columns = [r["name"] for r in db.execute("PRAGMA table_info(projects)")]
            legacy = columns and "identity" not in columns
            if legacy:
                db.execute("ALTER TABLE projects RENAME TO legacy_projects")
            db.execute("""CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY, root TEXT NOT NULL, folder TEXT NOT NULL, identity TEXT,
                detected TEXT NOT NULL, files TEXT NOT NULL, missing INTEGER NOT NULL DEFAULT 0,
                title TEXT, tags TEXT, cover TEXT, UNIQUE(root,folder,identity))""")
            if legacy:
                fields = "id,root,folder,detected,files,missing,title,tags,cover"
                db.execute(
                    f"INSERT INTO projects ({fields}) SELECT {fields} FROM legacy_projects"
                )
                db.execute("DROP TABLE legacy_projects")
            if "metadata" not in columns or legacy:
                db.execute("ALTER TABLE projects ADD COLUMN metadata TEXT")
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                for row in db.execute(
                    "SELECT id, folder, detected, files FROM projects"
                ).fetchall():
                    detected = set(json.loads(row["detected"]))
                    refreshed = detected | species(Path(row["folder"]).name)
                    for entry in json.loads(row["files"]):
                        path = Path(entry["path"])
                        if path.suffix.lower() in MODELS:
                            refreshed.update(species(path.stem))
                    if refreshed != detected:
                        db.execute(
                            "UPDATE projects SET detected=? WHERE id=?",
                            (json.dumps(sorted(refreshed)), row["id"]),
                        )
                db.execute("PRAGMA user_version=1")
    except Exception:
        db.close()
        raise
    return db


def children(directory):
    return sorted(
        (p for p in directory.iterdir() if not p.name.startswith(".")),
        key=lambda p: (p.name.casefold(), p.name),
    )


def kind(path):
    return path.lstat().st_mode


def cache_file(path, cache, expected, created):
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(
        dir=cache, prefix=".incoming-", delete=False
    ) as out:
        tmp = Path(out.name)
        try:
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
            out.flush()
            if fingerprint(path.stat()) != expected:
                raise ValueError(f"File changed during scan: {path.name}")
            key = digest.hexdigest()
            if not (cache / key).exists():
                os.replace(tmp, cache / key)
                created.add(key)
            return key
        finally:
            tmp.unlink(missing_ok=True)


def fingerprint(st):
    return [st.st_ino, st.st_size, st.st_mtime_ns]


def inventory(project, old, cache, warnings, created, direct_files=None):
    files = []
    found = set()
    cached = {f["path"]: f for f in old}

    def visit(paths):
        for path in paths:
            if path.parent == project and path.name.casefold() == FILENAME:
                continue
            st = path.lstat()
            if direct_files is not None and not stat.S_ISREG(st.st_mode):
                raise ValueError(f"Project file changed during scan: {path}")
            if stat.S_ISDIR(st.st_mode):
                visit(children(path))
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            rel = path.relative_to(project).as_posix()
            ext = path.suffix.lower()
            mime = PHOTO.get(ext) or ("model/stl" if ext == ".stl" else None)
            if ext in MODELS:
                found.update(species(path.stem))
            sig = fingerprint(st)
            key = None
            stale = False
            if mime:
                previous = cached.get(rel, {})
                key = (
                    previous.get("asset")
                    if previous.get("signature", [])[:3] == sig
                    and not previous.get("stale")
                    else None
                )
                if not key or not (cache / key).is_file():
                    try:
                        key = cache_file(path, cache, sig, created)
                    except OSError as exc:
                        if exc.errno not in {errno.ENOSPC, errno.EDQUOT}:
                            raise
                        key = previous.get("asset")
                        if key and not (cache / key).is_file():
                            key = None
                        stale = bool(key)
                        warnings.append(f"Preview storage full: {project.name}/{rel}")
            files.append(
                {
                    "path": rel,
                    "size": st.st_size,
                    "signature": sig,
                    "mime": mime,
                    "asset": key,
                    "stale": stale,
                }
            )

    visit(children(project) if direct_files is None else direct_files)
    return files, found


def sorted_target(path):
    if path.is_symlink():
        return path.resolve(strict=True)
    if sys.platform == "darwin" and stat.S_ISREG(kind(path)):
        # Foundation reads a Finder alias bookmark without starting Finder or mounting a volume.
        script = """ObjC.import('Foundation'); function run(a) {
            const url = $.NSURL.fileURLWithPath(a[0]);
            const data = $.NSURL.bookmarkDataWithContentsOfURLError(url, $());
            if (data.isNil()) return '';
            const target = $.NSURL.URLByResolvingBookmarkDataOptionsRelativeToURLBookmarkDataIsStaleError(
                data, 768, $(), $(), $());
            if (target.isNil()) throw Error('Unresolved bookmark');
            return ObjC.unwrap(target.path);
        }"""
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", script, str(path)],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        if result.stdout.rstrip("\n"):
            return Path(result.stdout.rstrip("\n")).resolve(strict=True)
    return None


def discover(root, layout, warnings):
    projects, links, direct_files = {}, [], {}
    for group in children(root):
        if group.name in {"_reports", "_photo_directory"}:
            continue
        if not stat.S_ISDIR(kind(group)):
            warnings.append(f"Skipped top-level entry: {group.name}")
            continue
        flat = []
        for path in children(group):
            if layout == "sorted" and path.name.casefold() == FILENAME:
                continue
            mode = kind(path)
            ext = path.suffix.lower()
            if stat.S_ISDIR(mode):
                projects[path] = (
                    set()
                    if layout == "monthly" or group.name == "_Unmapped"
                    else {group.name}
                )
            elif layout == "sorted":
                try:
                    target = sorted_target(path)
                except OSError as exc:
                    if exc.errno not in {errno.ENOENT, errno.ELOOP, errno.ENOTDIR}:
                        raise
                except (RuntimeError, subprocess.SubprocessError):
                    pass  # A symlink loop, unresolved bookmark, or resolver timeout.
                else:
                    if (
                        target is None
                        and stat.S_ISREG(mode)
                        and group.name != "_Unmapped"
                        and (ext in MODELS or ext in PHOTO)
                    ):
                        flat.append(path)
                        continue
                    links.append((path, target))
                    continue
                links.append((path, None))
            elif stat.S_ISREG(mode) and ext in MODELS:
                warnings.append(
                    f"Loose model needs project review: {path.relative_to(root)}"
                )
            else:
                warnings.append(f"Skipped non-project entry: {path.relative_to(root)}")
        if any(path.suffix.lower() in MODELS for path in flat):
            projects[group] = {group.name}
            direct_files[group] = flat
        else:
            links.extend((path, None) for path in flat)
    # Foundation may spell a discovered directory using decomposed Unicode or different case.
    by_identity = {}
    if links:
        for project in projects:
            st = project.stat()
            key = (st.st_dev, st.st_ino)
            if st.st_ino:
                by_identity[key] = project if key not in by_identity else None
    for path, target in links:
        if target is not None and target not in projects:
            st = target.stat()
            target = by_identity.get((st.st_dev, st.st_ino))
        if target in projects:
            if path.parent.name != "_Unmapped":
                projects[target].add(path.parent.name)
        else:
            warnings.append(
                f"Unresolved or non-project entry: {path.relative_to(root)}"
            )
    return projects, direct_files


@contextmanager
def inventory_lock(home, wait=True):
    home.mkdir(parents=True, exist_ok=True)
    with (home / "scan.lock").open("a") as lock:
        flags = fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(lock, flags)
        yield


def scan(home, root, layout):
    home, root = home.resolve(), root.resolve(strict=True)
    identity = root_identity(root)
    if home == root or root in home.parents or home in root.parents:
        raise ValueError("Choose a catalog storage directory separate from the source.")
    with inventory_lock(home), closing(connect(home)) as db:
        cache = home / "assets"
        cache.mkdir(exist_ok=True)
        # Reclaim only files that this catalog previously referenced or actually created.
        candidates = set()
        try:
            return scan_source(db, cache, root, layout, identity, candidates)
        finally:
            if candidates:
                for row in db.execute("SELECT files FROM projects"):
                    candidates.difference_update(
                        f["asset"] for f in json.loads(row["files"])
                    )
                for key in candidates:
                    if re.fullmatch("[0-9a-f]{64}", key):
                        (cache / key).unlink(missing_ok=True)
                        (home / "thumbnails" / (key + ".jpg")).unlink(missing_ok=True)


def remounted_project(versions, directory_id, path, files):
    # SMB can apply the same 64-bit inode offset to a directory and every child.
    birth = getattr(path.stat(), "st_birthtime", 0)
    if not birth:
        return None
    inode, stamp = directory_id.split(":", 1)
    candidates = [
        row
        for row in versions.values()
        if not row["missing"]
        and row["identity"]
        and row["identity"].split(":", 1)[1] == stamp
    ]
    if not candidates:
        return None
    if len(candidates) != 1:
        return None
    old = candidates[0]
    delta = int(inode) - int(old["identity"].split(":", 1)[0])
    current = {f["path"]: f for f in files}
    matched_hash = False
    for prior in project_files(old):
        entry = current.get(prior["path"])
        ino, size, mtime = prior["signature"][:3]
        if not entry or entry["signature"] != [(ino + delta) % (1 << 64), size, mtime]:
            return None
        if prior["asset"] and not prior.get("stale"):
            if prior["asset"] != entry["asset"]:
                return None
            matched_hash = True
    if not matched_hash:
        return None
    return old


def scan_source(db, cache, root, layout, identity, candidates):
    prior = db.execute("SELECT * FROM sources WHERE root=?", (str(root),)).fetchone()
    if prior and (prior["identity"] != identity or prior["layout"] != layout):
        raise ValueError(
            "This path belongs to a different source or layout. Prior scan preserved."
        )
    rows = db.execute("SELECT * FROM projects WHERE root=?", (str(root),)).fetchall()
    by_folder = {}
    for row in rows:
        by_folder.setdefault(row["folder"], {})[row["identity"]] = row

    warnings = []
    staged = []
    projects, direct_files = discover(root, layout, warnings)
    for path, tags in projects.items():
        folder = path.relative_to(root).as_posix()
        directory_id = root_identity(path)
        versions = by_folder.get(folder, {})
        previous = versions.get(directory_id)
        # Older databases have no directory identity. Only carry edits forward with
        # evidence that a previously inventoried original is still here.
        legacy = versions.get(None)
        if previous is None and legacy:
            for f in json.loads(legacy["files"]):
                original = path / f["path"]
                if (
                    original.is_file()
                    and original.resolve() == original
                    and fingerprint(original.stat()) == f["signature"][:3]
                ):
                    previous = legacy
                    break
        old_files = json.loads(previous["files"]) if previous else []
        candidates.update(f["asset"] for f in old_files if f["asset"])
        files, file_tags = inventory(
            path, old_files, cache, warnings, candidates, direct_files.get(path)
        )
        if previous is None and versions:
            previous = remounted_project(versions, directory_id, path, files)
            if previous:
                warnings.append(f"Verified after drive remount: {folder}")
            else:
                warnings.append(
                    f"Folder identity changed: {folder}. Previous project retained separately."
                )
        tags.update(species(path.name))
        tags.update(file_tags)
        project_id = previous["id"] if previous else str(uuid.uuid4())
        staged.append(
            (
                project_id,
                str(root),
                folder,
                directory_id,
                json.dumps(sorted(tags)),
                json.dumps(files),
                read_metadata(path, files=files),
            )
        )
    if root_identity(root) != identity or any(
        root_identity(root / entry[2]) != entry[3] for entry in staged
    ):
        raise ValueError("Source changed during scan. Prior inventory preserved.")
    with db:
        db.execute("UPDATE projects SET missing=1 WHERE root=?", (str(root),))
        db.executemany(
            """INSERT INTO projects(id,root,folder,identity,detected,files,metadata) VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET identity=excluded.identity,
                       detected=excluded.detected,files=excluded.files,metadata=excluded.metadata,missing=0""",
            staged,
        )
        db.execute(
            """INSERT OR REPLACE INTO sources VALUES(?,?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now'),?)""",
            (str(root), identity, layout, json.dumps(warnings)),
        )
    return len(projects), warnings


class MetadataSourceUnavailable(ValueError):
    """The previously scanned source or project is unavailable."""


def initialize_project(db, directory, fd, project_id):
    if read_metadata(directory, fd) is not None:
        return 0
    # Reserve portable fields before publishing them. A crash or later project
    # failure must not let the editor acknowledge a change that the file hides.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT title,tags,cover,metadata FROM projects WHERE id=?", (project_id,)
        ).fetchone()
        template = metadata_template(row)
        overrides = {k: v for k, v in template.items() if v is not None}
        db.execute(
            "UPDATE projects SET metadata=? WHERE id=?",
            (json.dumps(overrides), project_id),
        )
    try:
        return int(initialize_metadata(fd, template))
    except (OSError, ValueError) as exc:
        try:
            os.stat(FILENAME, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            with db:
                db.execute(
                    "UPDATE projects SET metadata=? WHERE id=?",
                    (row["metadata"], project_id),
                )
        except OSError:
            # Keep the reservation until the share can confirm the file is absent.
            pass
        if isinstance(exc, OSError):
            raise OSError(
                exc.errno or errno.EIO,
                exc.strerror or str(exc),
                str(directory / FILENAME),
            ) from exc
        raise


def refresh_metadata(home, root, initialize=False, project_id=None):
    """Refresh just the catalogued folders and their sidecars without loading assets."""
    root = root.resolve()
    with inventory_lock(home, wait=project_id is None), closing(connect(home)) as db:
        source = db.execute(
            "SELECT * FROM sources WHERE root=?", (str(root),)
        ).fetchone()
        if not source or not online(source):
            raise MetadataSourceUnavailable(
                f"Reconnect the previously scanned source: {root}"
            )
        query = "SELECT id, folder, identity, files FROM projects WHERE root=? AND missing=0"
        params = [str(root)]
        if project_id is not None:
            query += " AND id=?"
            params.append(project_id)
        rows = db.execute(query, params).fetchall()
        if project_id is not None and not rows:
            raise MetadataSourceUnavailable(
                "Project is missing. Reconnect the source and scan it again."
            )

        def checked_folder(row):
            path = root / row["folder"]
            try:
                matches = (
                    root in path.parents
                    and path.resolve(strict=True) == path
                    and root_identity(path) == row["identity"]
                )
            except (FileNotFoundError, NotADirectoryError):
                matches = False
            if not matches:
                raise MetadataSourceUnavailable(
                    f"Project moved or changed. Rescan first: {path}"
                )
            return path

        if initialize:
            for row in rows:
                read_metadata(checked_folder(row), files=project_files(row))
        staged = []
        created = 0
        for row in rows:
            directory = checked_folder(row)
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                if directory_identity(os.fstat(fd)) != row["identity"]:
                    raise ValueError(f"Project changed during refresh: {directory}")
                if initialize:
                    created += initialize_project(db, directory, fd, row["id"])
                staged.append((read_metadata(directory, fd, project_files(row)), row["id"]))
            finally:
                os.close(fd)
        if not online(source):
            raise ValueError("Source disconnected during metadata refresh.")
        for row in rows:
            checked_folder(row)
        with db:
            db.executemany("UPDATE projects SET metadata=? WHERE id=?", staged)
    return created, len(staged)


def project_labels(row):
    # Snapshots can also be exported from databases created before metadata files.
    try:
        raw_metadata = row["metadata"]
    except (IndexError, KeyError):
        raw_metadata = None
    metadata = json.loads(raw_metadata) if raw_metadata else {}
    title = metadata.get("title") or row["title"] or Path(row["folder"]).name
    tags = metadata.get("pokemon")
    if tags is None:
        tags = json.loads(row["tags"] or row["detected"])
    return title, tags, metadata


def project_files(row):
    return [f for f in json.loads(row["files"]) if f["path"].casefold() != FILENAME]


def describe(row, detail=False, member=None):
    files = project_files(row)
    title, tags, metadata = project_labels(row)
    chosen_cover = metadata.get("cover", row["cover"])
    members = metadata.get("members", {})
    parent_title = title
    shared_paths = set(metadata.get("shared", []))
    shared = [f for f in files if f["path"] in shared_paths]
    if member is not None:
        selection = members[member]
        title, tags = selection["title"], selection["pokemon"]
        allowed = set(selection["files"])
        files = [f for f in files if f["path"] in allowed]
        # A collection cover may be a group shot. Rank the member's own photos.
        chosen_cover = None
    elif metadata.get("joint"):
        standalone_files = {p for m in members.values() for p in m["files"]}
        exclusive = standalone_files - shared_paths
        files = [f for f in files if f["path"] not in exclusive]
    photo_info = metadata.get("photos", {})
    photos = [f for f in files if (f["mime"] or "").startswith("image/") and f["asset"]]
    shared_photos = []

    def category(f):
        return photo_info.get(f["path"], {}).get("category", "Other")

    if member and not any(category(f) == "Full renders" for f in photos):
        shared_photos = [
            f
            for f in shared
            if f["asset"] and f["path"] not in allowed
            and (not photos or category(f) == "Full renders")
            and set(tags).intersection(photo_info.get(f["path"], {}).get("pokemon", []))
        ]
        photos = photos + shared_photos
    cover = next((f for f in photos if f["path"] == chosen_cover), None)
    if not cover and photos:

        def cover_rank(photo):
            tokens = set(words(Path(photo["path"]).stem).split())
            return (
                PHOTO_CATEGORIES.index(category(photo)),
                bool(
                    member
                    and photo["path"] in shared_paths
                    and photo["path"] != metadata.get("cover")
                ),
                "cover" not in tokens,
                bool(
                    member
                    and photo_info.get(photo["path"], {}).get("pokemon")
                    and set(photo_info[photo["path"]]["pokemon"]) != set(tags)
                ),
                not tokens.intersection({"color", "col", "render"}),
                not tokens.intersection({"1", "01"}),
                photo["path"],
            )

        cover = min(photos, key=cover_rank)
    data = {
        "id": row["id"],
        "title": title,
        "tags": tags,
        "root": row["root"],
        "folder": row["folder"],
        "missing": bool(row["missing"]),
        "fileCount": len(files),
        "stlCount": sum(f["mime"] == "model/stl" for f in files),
        "cover": cover["asset"] if cover else None,
        "coverExt": Path(cover["path"]).suffix.lower()[1:] if cover else None,
    }
    if member is not None:
        data.update(member=member, collection=parent_title)
    if detail:
        data.update(
            joint=bool(metadata.get("joint")),
            keywords=metadata.get("keywords", []),
            sharedPhotos=[
                {k: f[k] for k in ("path", "asset", "mime", "stale") if k in f}
                for f in shared_photos
            ],
            sharedPaths=[f["path"] for f in shared],
            members=[
                {"key": k, "title": m["title"], "pokemon": m["pokemon"],
                 "speciesKeys": [words(s) for s in m["pokemon"]]}
                for k, m in members.items()
            ],
            photos={
                f["path"]: photo_info[f["path"]]
                for f in photos
                if f["path"] in photo_info
            },
            files=[
                dict(
                    {k: v for k, v in f.items() if k != "signature"},
                    canOpen=Path(f["path"]).suffix.lower() in OPENABLE,
                )
                for f in files
            ],
            coverPath=cover["path"] if cover else "",
            chosenCover=chosen_cover,
            metadataFields=list(metadata),
            notes=metadata.get("notes", ""),
        )
    return data
