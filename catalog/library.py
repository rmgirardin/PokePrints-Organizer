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
from contextlib import closing
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHOTO = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
}
MODELS = {".stl", ".3mf", ".obj", ".chitubox"}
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


def root_identity(path):
    st = path.stat()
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


def scan(home, root, layout):
    home, root = home.resolve(), root.resolve(strict=True)
    identity = root_identity(root)
    if home == root or root in home.parents or home in root.parents:
        raise ValueError("Choose a catalog storage directory separate from the source.")
    home.mkdir(parents=True, exist_ok=True)
    # Only scanners share this lock. The browser can save edits while a scan copies files.
    with (home / "scan.lock").open("a") as lock, closing(connect(home)) as db:
        fcntl.flock(lock, fcntl.LOCK_EX)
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
        if previous is None and versions:
            warnings.append(
                f"Folder identity changed: {folder}. Previous project retained separately."
            )
        old_files = json.loads(previous["files"]) if previous else []
        candidates.update(f["asset"] for f in old_files if f["asset"])
        files, file_tags = inventory(
            path, old_files, cache, warnings, candidates, direct_files.get(path)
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
            )
        )
    if root_identity(root) != identity or any(
        root_identity(root / entry[2]) != entry[3] for entry in staged
    ):
        raise ValueError("Source changed during scan. Prior inventory preserved.")
    with db:
        db.execute("UPDATE projects SET missing=1 WHERE root=?", (str(root),))
        db.executemany(
            """INSERT INTO projects(id,root,folder,identity,detected,files) VALUES(?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET identity=excluded.identity,
                       detected=excluded.detected,files=excluded.files,missing=0""",
            staged,
        )
        db.execute(
            """INSERT OR REPLACE INTO sources VALUES(?,?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now'),?)""",
            (str(root), identity, layout, json.dumps(warnings)),
        )
    return len(projects), warnings


def describe(row, detail=False):
    files = json.loads(row["files"])
    photos = [f for f in files if (f["mime"] or "").startswith("image/") and f["asset"]]
    cover = next((f for f in photos if f["path"] == row["cover"]), None)
    if not cover and photos:
        cover = min(
            photos,
            key=lambda f: (
                "cover" not in words(Path(f["path"]).stem).split(),
                f["path"],
            ),
        )
    data = {
        "id": row["id"],
        "title": row["title"] or Path(row["folder"]).name,
        "tags": json.loads(row["tags"] or row["detected"]),
        "root": row["root"],
        "folder": row["folder"],
        "missing": bool(row["missing"]),
        "fileCount": len(files),
        "cover": cover["asset"] if cover else None,
        "coverExt": Path(cover["path"]).suffix.lower()[1:] if cover else None,
    }
    if detail:
        data.update(
            files=[{k: v for k, v in f.items() if k != "signature"} for f in files],
            coverPath=cover["path"] if cover else "",
            chosenCover=row["cover"],
        )
    return data
