"""Editable project metadata, separate from model and photo files."""

import ctypes
import errno
import json
import os
import stat
import sys
import uuid
from pathlib import PurePosixPath

FILENAME = "pokeprints.json"
FIELDS = ("title", "pokemon", "cover", "notes")


def read_metadata(directory, directory_fd=None):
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
        for key, value in fields.items():
            if key == "pokemon":
                if not isinstance(value, list) or any(
                    not isinstance(s, str) or not s.strip() or len(s) > 128
                    for s in value
                ):
                    raise ValueError("pokemon must be a list of names")
                fields[key] = list(dict.fromkeys(s.strip() for s in value))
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
