"""Build a local, movable PokePrints.app using an existing catalog/npm install."""

import argparse
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CATALOG))
from app import STATIC

APPLET = """
on run
    set resources to POSIX path of (path to resource "catalog")
    try
        do shell script "/usr/bin/python3 -B " & quoted form of (resources & "/launch.py")
    on error reason
        display alert "PokePrints could not open" message reason as warning
    end try
end run
"""


def build(destination):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(
            f"{destination} already exists. Choose a new build location."
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        bundle = Path(staging) / "PokePrints.app"
        subprocess.run(
            ["/usr/bin/osacompile", "-o", str(bundle)],
            input=APPLET,
            text=True,
            check=True,
        )
        contents = bundle / "Contents"
        resources = contents / "Resources"
        runtime = resources / "catalog"
        for name in (
            "app.py",
            "library.py",
            "metadata.py",
            "snapshot.py",
            "node_modules/three/LICENSE",
            "web/snapshot-data.js",
            *(path for path, _ in STATIC.values()),
        ):
            target = runtime / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(CATALOG / name, target)
        shutil.copy2(CATALOG / "mac/launch.py", runtime)
        shutil.copytree(CATALOG / "gallery", runtime / "gallery", dirs_exist_ok=True)
        shutil.copytree(CATALOG.parent / "scripts/data", resources / "scripts/data")
        shutil.copy2(CATALOG.parent / "LICENSE", resources)
        plist = contents / "Info.plist"
        info = plistlib.loads(plist.read_bytes())
        info.update(
            CFBundleIdentifier="local.pokeprints.catalog",
            CFBundleName="PokePrints",
            CFBundleShortVersionString="1.1.2",
            CFBundleVersion="7",
            LSUIElement=True,
        )
        plist.write_bytes(plistlib.dumps(info))
        subprocess.run(
            ["/usr/bin/codesign", "--force", "--sign", "-", str(bundle)], check=True
        )
        subprocess.run(
            ["/usr/bin/codesign", "--verify", "--strict", str(bundle)], check=True
        )
        bundle.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    try:
        build(parser.parse_args().destination.expanduser().absolute())
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
