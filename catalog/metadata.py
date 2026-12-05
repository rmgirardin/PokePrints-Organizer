"""Editable project metadata, separate from model and photo files."""

import ctypes
import errno
import json
import os
import re
import stat
import sys
import uuid
from pathlib import PurePosixPath

FILENAME = "pokeprints.json"
FIELDS = ("title", "pokemon", "cover", "notes", "keywords", "members", "photos", "shared", "joint")
PHOTO_CATEGORIES = ("Full renders", "Clay", "Other")


def names(value, field):
    if not isinstance(value, list) or any(
        not isinstance(name, str) or not name.strip() or len(name) > 128
        for name in value
    ):
        raise ValueError(f"{field} must be a list of names")
    return list(dict.fromkeys(name.strip() for name in value))


def relative_path(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected a project-relative path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or value == "."
        or ".." in path.parts
        or "\\" in value
    ):
        raise ValueError(f"invalid project-relative path: {value}")
    return value


def validate_inventory(fields, files):
    paths = {entry["path"]: entry for entry in files}
    for path in fields.get("photos", {}):
        if not (paths.get(path, {}).get("mime") or "").startswith("image/"):
            raise ValueError(f"photo absent from inventory: {path}")
    missing_shared = set(fields.get("shared", [])) - paths.keys()
    if missing_shared:
        raise ValueError(f"shared files absent from inventory: {sorted(missing_shared)}")
    for key, member in fields.get("members", {}).items():
        missing = set(member["files"]) - paths.keys()
        if missing:
            raise ValueError(f"{key}: files absent from inventory: {sorted(missing)}")


def validate_members(value, joint):
    minimum = 1 if joint else 2
    if not isinstance(value, dict) or len(value) < minimum:
        raise ValueError(f"members must contain at least {minimum} named entries")
    for key, member in value.items():
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ValueError(f"invalid member key: {key}")
        if not isinstance(member, dict) or member.keys() != {
            "title",
            "pokemon",
            "files",
        }:
            raise ValueError(f"{key}: expected title, pokemon and files")
        title = member["title"]
        if not isinstance(title, str) or not 0 < len(title.strip()) <= 512:
            raise ValueError(f"{key}: expected a member title")
        member["pokemon"] = names(member["pokemon"], "pokemon")
        paths = member["files"]
        if not member["pokemon"] or not isinstance(paths, list) or not paths:
            raise ValueError(f"{key}: expected species and member files")
        member["files"] = list(dict.fromkeys(relative_path(path) for path in paths))


def validate_photos(value):
    if not isinstance(value, dict):
        raise TypeError("photos must map photo paths to categories and species")
    for path, photo in value.items():
        relative_path(path)
        if (
            not isinstance(photo, dict)
            or photo.keys() - {"category", "pokemon"}
            or photo.get("category") not in PHOTO_CATEGORIES
        ):
            raise ValueError(f"{path}: expected Full renders, Clay or Other")
        if "pokemon" in photo:
            photo["pokemon"] = names(photo["pokemon"], "pokemon")


def read_metadata(directory, directory_fd=None, files=None):
    path = directory / FILENAME
    try:
        fd = os.open(
            path if directory_fd is None else FILENAME,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError(f"{path}: {exc.strerror}") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValueError("expected a regular file")
        with os.fdopen(fd, "rb") as stream:
            content = stream.read(65537)
        if len(content) > 65536:
            raise ValueError("metadata exceeds 64 KiB")
        data = json.loads(content.decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise TypeError("expected a JSON object")
        unknown = data.keys() - set(FIELDS)
        if unknown:
            raise ValueError(
                f"unknown fields {sorted(unknown)!r}; allowed fields are {', '.join(FIELDS)}"
            )
        fields = {k: v for k, v in data.items() if v is not None}
        joint = fields.get("joint", False)
        if "joint" in fields and (joint is not True or "members" not in fields):
            raise ValueError("joint requires true and standalone members")
        for key, value in fields.items():
            if key in ("pokemon", "keywords"):
                fields[key] = names(value, key)
            elif key == "shared":
                if not isinstance(value, list) or "members" not in fields:
                    raise ValueError("shared requires members and a list of file paths")
                fields[key] = list(dict.fromkeys(relative_path(path) for path in value))
            elif key == "members":
                validate_members(value, joint)
            elif key == "joint":
                continue
            elif key == "photos":
                validate_photos(value)
            elif not isinstance(value, str):
                raise ValueError(f"{key} must be text")
            elif key == "title" and (not value.strip() or len(value) > 512):
                raise ValueError("title must be 1 to 512 characters")
            elif key == "title":
                fields[key] = value.strip()
            elif key == "cover":
                cover = PurePosixPath(value)
                if (
                    not value.strip()
                    or cover == PurePosixPath(".")
                    or cover.is_absolute()
                    or ".." in cover.parts
                    or "\\" in value
                ):
                    raise ValueError("cover must be a project-relative photo path")
                fields[key] = cover.as_posix()
        if "members" in fields:
            owned = {p for m in fields["members"].values() for p in m["files"]}
            if not joint and owned.intersection(fields.get("shared", [])):
                raise ValueError("a shared file cannot also belong to a member")
            member_species = {
                s for m in fields["members"].values() for s in m["pokemon"]
            }
            if joint:
                depicted = set(fields.get("pokemon", []))
                if len(depicted) < 2 or not member_species <= depicted:
                    raise ValueError("standalone species must belong to the joint model")
            elif "pokemon" in fields and set(fields["pokemon"]) != member_species:
                raise ValueError("collection pokemon must match the species in members")
            fields.setdefault("pokemon", sorted(member_species))
        if files is not None:
            validate_inventory(fields, files)
        result = json.dumps(fields, ensure_ascii=False)
        result.encode("utf-8")  # SQLite text must contain valid Unicode scalar values.
        return result
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def metadata_template(row):
    return {
        "title": row["title"],
        "pokemon": json.loads(row["tags"]) if row["tags"] else None,
        "cover": row["cover"],
        "notes": None,
    }


def initialize_metadata(directory_fd, template):
    """Create a portable template without replacing an existing sidecar."""
    try:
        os.stat(FILENAME, dir_fd=directory_fd, follow_symlinks=False)
        return False
    except FileNotFoundError:
        pass
    content = (json.dumps(template, ensure_ascii=False, indent=2) + "\n").encode()
    if len(content) > 65536:
        raise ValueError("Existing corrections exceed the 64 KiB metadata limit.")
    name = ".pokeprints-" + uuid.uuid4().hex + ".tmp"
    fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666, dir_fd=directory_fd)
    keep_draft = False
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if sys.platform == "darwin":
            rename = ctypes.CDLL(None, use_errno=True).renameatx_np
            if rename(
                directory_fd, os.fsencode(name), directory_fd, os.fsencode(FILENAME), 4
            ):
                error = ctypes.get_errno()
                if error == errno.EEXIST:
                    return False
                if error != errno.ENOTSUP:
                    raise OSError(error, os.strerror(error), FILENAME)
                # SMB may create the destination and lose its reply. The synced
                # draft remains recoverable until publication is confirmed.
                keep_draft = True
                try:
                    try:
                        target = os.open(
                            FILENAME,
                            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                            0o666,
                            dir_fd=directory_fd,
                        )
                    except FileExistsError:
                        keep_draft = False
                        return False
                    with os.fdopen(target, "wb", buffering=0) as stream:
                        if stream.write(content) != len(content):
                            raise OSError(errno.EIO, "Incomplete metadata write")
                        os.fsync(stream.fileno())
                except OSError as exc:
                    raise OSError(
                        exc.errno or errno.EIO,
                        f"Check {FILENAME} against the complete draft {name}: {exc.strerror or str(exc)}",
                    ) from exc
                keep_draft = False
        else:
            try:
                os.link(
                    name, FILENAME, src_dir_fd=directory_fd, dst_dir_fd=directory_fd
                )
            except FileExistsError:
                return False
        return True
    finally:
        if not keep_draft:
            try:
                os.unlink(name, dir_fd=directory_fd)
            except OSError:
                # Cleanup can fail when the share drops. Preserve the publication result.
                pass
