# PokePrints Organizer

![Platform macOS](https://img.shields.io/badge/platform-macOS-black)
![Shell Bash](https://img.shields.io/badge/shell-bash-4EAA25)
[![License MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

## Local print catalog

Browse project photos, inspect the original file tree, and rotate individual STL models in a local browser. The catalog scans sources read-only and caches photos and full-detail STL previews on your Mac. It runs independently of the older organizer scripts.

On your Mac, open **PokePrints** in your home **Applications** folder. You can drag the app to the Dock. It opens the personal catalog in your default browser and starts the local server when needed. PhotoVault can be disconnected. The first time you use **Show in Finder** or **Open file** on PhotoVault, allow PokePrints to access network volumes when macOS asks.

To build the Mac launcher from a fresh checkout, install the Xcode Command Line Tools (for `/usr/bin/python3`) and npm, then run:

```bash
cd catalog
npm ci
/usr/bin/python3 mac/build.py "$HOME/Applications/PokePrints.app"
```

The app includes the catalog code, Pokémon data and 3D viewer. Its data lives separately in `~/Library/Application Support/PokePrints/`. For an upgrade, build to a new location, stop the installed server with the command below, then replace the previous app in Finder and reopen it. This command is for the app installed in your home Applications folder.

```bash
/usr/bin/pkill -f "$HOME/Applications/PokePrints[.]app/Contents/Resources/catalog/app[.]py serve$"
```

From the repository root, use Python 3.9 or later and npm to start the two-part Togepi sample:

```bash
cd catalog
npm ci
npm start
```

Open [PokePrints on this Mac](http://127.0.0.1:8765/), select **Togepi**, then **Togepi Egg Display**, and choose **Parts**. Drag to rotate, Shift-drag to pan, scroll or pinch to zoom, or focus the viewer and use the arrow and plus/minus keys. The sample contains two synthetic STL solids and two renders of those models. npm downloads the viewer once. Subsequent launches work offline.

The home page groups projects by Pokémon. A project with several species appears under each one. Projects without a species are under **Unassigned**. Browsing uses the Mac’s saved inventory and a bundled [Pokémon Showdown sprite sheet](https://play.pokemonshowdown.com/sprites/pokemonicons-sheet.png). Opening a species loads project thumbnails and shows how many STL files each project contains. The automatic cover prefers a full render when photos have categories. Within a category it favors a named cover, then a color render. Opening **Parts** shows the component list. STL previews load from the Mac cache. For a part larger than 25 MiB, choose **Load preview** or select the file to inspect it. Scanning, **Show in Finder**, and **Open file** access the original source.

The main collection is `/Volumes/PhotoVault/MyPokePrints` on pi-NAS. Each month contains project folders. From `catalog/`, scan it when the share is mounted, then open the local catalog:

```bash
python3 app.py scan "/Volumes/PhotoVault/MyPokePrints" --layout monthly
python3 app.py serve
```

Choose `monthly` for `Month/Project` or `sorted` for `Species/Project`. A species folder with its own model files becomes a project containing its direct models and photos. Each immediate subfolder remains a separate project. With a sorted source the scanner groups resolved project shortcuts with their canonical project. It reports unresolved entries for review. Reload the library after a scan or drive change. Use **Edit project** to correct titles, species, or covers. **Show in Finder** and **Open file** use the connected original; cached photos and rotatable parts remain available after disconnection.

The sample uses its own local catalog in `~/Library/Application Support/PokePrints Demo/`. Stop the sample server before opening your real catalog on the same port.

Catalog data lives in `~/Library/Application Support/PokePrints/`. Use `python3 app.py serve` to reopen it without rescanning. For a separate catalog, put `--data-dir "/path/to/local/catalog"` before the command on every run. Press Control-C in the server terminal to stop it. Run `npm test` for the scanner regression checks.

If a drive remounts at a different path, use its original mount path to keep existing project links. If metadata reload reports a changed project after an SMB remount, run a normal scan. This requires the source root to retain its identity. If the root changes, the catalog preserves the earlier inventory and refuses the scan. With the same source root, it can reconnect the existing ID when the directory birth time, file paths, sizes, timestamps, cached content hashes and inode changes agree for the previously recorded files, including at least one cached content hash. Extra files can be added between scans. An ambiguous match gets a separate entry and the prior ID retains its corrections. Cache size follows the full-size photos and STLs you scan.

The local catalog supports STL inspection. Other formats appear in the inventory. **Open file** sends CHITUBOX and Lychee project files to their associated Mac app.

### Back up and restore the Mac catalog

The release backup is in `~/Library/Application Support/PokePrints Backups/`, with a dated folder for each snapshot. A snapshot contains a consistent SQLite database and the cached files under `assets/`. Keep these together to restore project links, Mac-only corrections, photos and model previews. On the same APFS volume the snapshots can share disk blocks. A copy on another disk also protects against loss of the Mac’s storage.

After scans or edits you want to keep, run this in Terminal. It waits for any scan to finish and keeps the inventory and assets together while the catalog stays open. Only completed backups appear as dated folders. Copy the completed folder to a separate disk for recovery if the Mac fails.

```bash
(
  set -e
  data="$HOME/Library/Application Support/PokePrints"
  backups="$HOME/Library/Application Support/PokePrints Backups"
  mkdir -p "$backups"
  stage=$(mktemp -d "$backups/.partial-$(date +%Y%m%d-%H%M%S)-XXXXXX")
  cd "$stage"
  /usr/bin/lockf -k "$data/scan.lock" /bin/sh -ec '
    test -s "$1/catalog.sqlite3" || { echo "Catalog database missing" >&2; exit 1; }
    /usr/bin/sqlite3 -cmd ".timeout 30000" "$1/catalog.sqlite3" ".backup catalog.sqlite3"
    /bin/cp -cR "$1/assets" assets
  ' backup "$data"
  final="$backups/${stage##*/.partial-}"
  cd "$backups"
  mv "$stage" "$final"
  echo "$final"
)
```

If a backup fails, fix the reported error and run it again. Once the retry finishes, you can remove the failed attempt’s hidden `.partial-*` folder from PokePrints Backups.

To test a dated snapshot in a fresh directory on the same APFS volume, set `snapshot` to its path and run:

```bash
restore=$(mktemp -d)
cp -c "$snapshot/catalog.sqlite3" "$restore/catalog.sqlite3"
cp -cR "$snapshot/assets" "$restore/assets"
python3 catalog/app.py --data-dir "$restore" serve --port 8768
```

Open [the restored catalog](http://127.0.0.1:8768/). After confirming it works, you can stop the personal server, move its existing data folder aside and put the restored folder at the personal data path.

### Editable project metadata

Each project can have a UTF-8 file named `pokeprints.json` alongside its photos and models. For example:

```json
{
  "title": "Suicune Bust",
  "pokemon": ["Suicune"],
  "cover": "Photos/Front.jpg",
  "notes": "Check the mane supports before printing."
}
```

Use the actual project-relative filename for the cover. Each field is optional. A value in the file takes precedence over a saved catalog edit. Removing the field or setting it to `null` restores the catalog value. An empty Pokémon list explicitly puts the project in **Unassigned**. Notes appear only in the local project view.

Use the project's `pokemon` list for the species depicted in the print. A joint sculpture such as Gen 1 Statue appears under Bulbasaur, Charmander and Squirtle with the same photos and parts. List costume inspirations, forms, themes and printing options in `keywords`. You can search for these in the local catalog.

For a set of separately printable designs, add `members` to the same sidecar. Give each member a stable lowercase key such as `pikachu`, a display `title`, its own `pokemon` list and a `files` list of exact relative paths. Include the member's models, slicer files and individual photos. The collection's species are the union of its members. Each member has a **Related** section linking to its siblings. List group renders, combined plates and common parts in the optional `shared` array. These appear under **Shared collection files**. New or unassigned files remain in the parent inventory. A set of variants of one species gets a single browse card. Open it to choose a design.

For a joint model that also includes complete individual prints, set `"joint": true`, list every species in the assembled piece under `pokemon`, and use `members` for the standalone designs. Assign their dedicated models and photos by exact file path. The remaining files belong to the joint model. If the statue and a standalone use the same body or accessory, list that path in both the member and `shared`. The catalog shows one statue entry under each depicted Pokémon. On its page, **Standalone** lists prints of the Pokémon you browsed and **Related** lists the others. Opening the statue directly shows all its standalone options together.

Use `photos` to record what each image shows. A finished color or material render belongs in **Full renders**, an unpainted sculpt view in **Clay**, and an assembly diagram, exploded view, slicer screenshot or physical print photo in **Other**. List the Pokémon pictured in each image. A gallery image can show a Pokémon whose model lives in another folder. For example:

```json
{
  "photos": {
    "pikachu render 1 copy.jpg": {"category": "Full renders", "pokemon": ["Pikachu"]},
    "pikachu clay copy.jpg": {"category": "Clay", "pokemon": ["Pikachu"]},
    "assembly.jpg": {"category": "Other", "pokemon": []}
  }
}
```

The Photos tab opens on the cover. Select a category to change views or use **Pokémon in photo** to narrow a mixed album. When a member has no individual full render, the catalog can show a labeled collection photo that includes its species. Open **View full collection** to edit the parent project or reload its sidecar.

After saving the file, open **Edit project → Reload metadata file**. The index and project use the refreshed corrections, including when PhotoVault is later disconnected. Editable fields in the browser continue to save on the Mac. Fields set in the JSON file are edited there.

From `catalog/`, run `python3 app.py metadata "/Volumes/PhotoVault/MyPokePrints" --init` to create missing files for previously scanned projects. It includes existing manual corrections and preserves existing files. If a write fails partway through, rerun the command after fixing the problem. Completed templates keep their corrections. On shares that lack exclusive rename, an interrupted write can leave an incomplete new sidecar. In the affected project, press Command-Shift-Period in Finder to see the complete hidden `.pokeprints-*.tmp` draft. After reconnecting, compare the draft with `pokeprints.json`, repair an incomplete file, and reload. If the file was never created, retry initialization. After checking the correction in the catalog, you can remove that recovery draft. For an older catalog that has never recorded project folder identities, run a normal scan once before initialization. Omit `--init` to import edits across the collection without scanning models or photos. Ordinary scans also read the files. Invalid metadata reports the offending path and keeps the last successful inventory.

## Photo gallery snapshot

From `catalog/`, build a standalone gallery from the demo and preview it on this Mac:

```bash
snapshot=$(python3 app.py --data-dir "$HOME/Library/Application Support/PokePrints Demo" export-gallery)
npx wrangler@4.99.0 dev --local --ip 127.0.0.1 --port 8766 --config "$snapshot/wrangler.jsonc"
```

Open [the gallery preview](http://127.0.0.1:8766/tools/pokeprints/). The Mac and the private gallery use the same catalog interface. Choose a Pokémon sprite to see its projects, or search by Pokémon or project name. Open a project to browse its photo categories, related designs and relative file inventory. The Mac adds private details, editing, Finder actions and the model viewer. The phone view works from the snapshot alone.

Once published, bookmark `https://girard.in/tools/pokeprints/`. On a Mac, open the updated PokePrints app once to start its local server. If the browser asks to let girard.in connect to the local app, choose Allow to enable automatic switching. The visible gallery checks every five seconds. When a scanned PhotoVault source reconnects, the tab opens the local catalog. If you are viewing a project, it opens **Parts** for that same project when its own source is connected. While PhotoVault is connected, you can browse other local projects. Disconnecting returns you to the published project, or the gallery index for an unpublished project. If the local server stops answering, the tab returns after two failed checks. An open editor waits for you to save or cancel first.

With the app stopped or browser access blocked, you can still browse the published photos. Automatic switching was verified in Chromium. WebKit blocked the gallery’s loopback request in testing. In that case, select **Open on this Mac** on a project page to check that project’s source and open the inspector when it is connected. Opening PokePrints directly lets you inspect cached models even while PhotoVault is disconnected.

Use `python3 app.py export-gallery` for your regular catalog. It reads cached photos even when the drive is disconnected. Each export gets its own directory under `gallery-snapshots/`. Only its `public/` folder is served. It contains the shared interface and sprite sheet, read-only catalog JSON, and JPEGs generated from decoded pixels. Projects marked missing are omitted. An export error preserves earlier snapshots.

For a replacement release, pass `export-gallery --previous <last-published-snapshot-id>` to include photos still referenced by the previous version. Use the directory name of the last snapshot actually released.

The included Worker configuration disables public worker and preview URLs. The family site's `/tools/pokeprints/` Pages Function sits behind Cloudflare Access and forwards page and photo reads through its production-only `POKEPRINTS` binding to `pokeprints-gallery`. The loopback preview serves the snapshot directly. See the [catalog design](docs/superpowers/specs/2026-12-01-print-catalog-design.md).

## Legacy organizer scripts

These scripts move, rename, and flatten folders. The project review reproduced file overwrites during cleanup and source deletion during gallery replacement. Use disposable copies for the examples below.

## What this does

- Sorts project folders into Pokemon-centric directories.
- Creates shortcuts for multi-Pokemon projects (`alias` or `symlink`).
- Normalizes folder/file naming in sorted output.
- Applies a readability pass to internal names.
- Generates a photo directory (`Directory.html`) with one preferred image per project.

## Example transformation

Input layout (`To Sort`):

```text
To Sort/
└── January 2026/
	├──Pikachu Statue/
	├── Eevee Pikachu Diorama/
	└── Charizard Bust/
```

Sorted output (`Sorted by Pokemon`):

```text
Sorted by Pokemon/
├── Pikachu/
│   ├── January 2026 - Pikachu Statue/
│   └── Eevee Pikachu Diorama              # canonical OR shortcut
├── Eevee/
│   └── Eevee Pikachu Diorama              # canonical OR shortcut
├── Charizard/
│   └── Charizard Bust/
└── _reports/
```

For multi-Pokemon projects, the scripts create one canonical project folder and place shortcuts (Finder aliases or symlinks) in other matching Pokemon folders.

## Requirements

- macOS (Finder aliases use `osascript`).
- `bash`, `perl`, and standard Unix utilities (`find`, `awk`, `sed`, `sort`, `stat`, `ln`, `cp`, `mv`).
- If you want cross-platform-like shortcut behavior, use `--shortcut-type symlink` instead of Finder aliases.

## Repository layout

- `scripts/run_pokemon_pipeline.sh`: End-to-end runner (sort + normalize + humanize).
- `scripts/sort_pokemon_models.sh`: Stage 1 only (sorting + shortcut creation + manifest).
- `scripts/normalize_sorted_names.sh`: Stage 2 only (project/folder normalization + shortcut recreation).
- `scripts/humanize_sorted_names.sh`: Stage 3 only (readability cleanup).
- `scripts/build_project_photo_directory.sh`: Builds gallery assets and HTML directory.
- `scripts/data/pokedex_token_stream.txt`: Pokemon token catalog used for matching.
- `scripts/data/pokemon_aliases.tsv`: Alias mappings for name detection.

## Quick start

From the repository root:

```bash
./scripts/run_pokemon_pipeline.sh \
  --base-dir "/path/to/To Sort" \
  --output-root "/path/to/Sorted by Pokemon" \
  --dry-run \
  --verbose
```

Apply changes:

```bash
./scripts/run_pokemon_pipeline.sh \
  --base-dir "/path/to/To Sort" \
  --output-root "/path/to/Sorted by Pokemon" \
  --apply
```

Build/update the photo directory:

```bash
./scripts/build_project_photo_directory.sh \
  --sorted-dir "/path/to/Sorted by Pokemon" \
  --output-root "/path/to/photo-directory" \
  --apply
```

## Safety and behavior notes

- `--dry-run` is the default for all scripts.
- Existing destination folders are reused; project folders are never merged.
- Name collisions are auto-resolved with ` (Variant N)` suffixes.
- If `--output-root` contains `--base-dir`, pipeline Stage 2 and Stage 3 are auto-skipped for safety.
- Stage 2 and Stage 3 should be run on a dedicated sorted root.

## Photo directory behavior

`build_project_photo_directory.sh`:

- Works incrementally by default.
- Chooses preferred preview images (favoring names that include `Color` and/or `1`).
- Resolves both symlink and Finder alias project shortcuts.
- Skips support-only project names (for example `FDM`, `Single Material`, `Supported`).
- Writes/merges `photo_manifest.tsv` based on `--manifest-mode`:
  - `append` (default): keep old rows not seen in current scan.
  - `rewrite`: only current scan entries.
- Stores per-project file metadata in `photo_manifest.tsv` (`project_file_total`, `project_file_summary`) so `Directory.html` can render without rescanning source folders.
- Rebuilds `Directory.html` on each apply using merged manifest rows.

Use a full rebuild only when needed:

```bash
./scripts/build_project_photo_directory.sh \
  --sorted-dir "/path/to/Sorted by Pokemon" \
  --output-root "/path/to/photo-directory" \
  --replace \
  --manifest-mode rewrite \
  --apply
```

Recommended for a standalone archive snapshot (independent files + refreshed manifest):

```bash
./scripts/build_project_photo_directory.sh \
  --sorted-dir "/path/to/Sorted by Pokemon" \
  --output-root "/path/to/photo-directory" \
  --link-mode copy \
  --replace \
  --manifest-mode rewrite \
  --apply
```

## Script reference

### `run_pokemon_pipeline.sh`

Usage:

```bash
./scripts/run_pokemon_pipeline.sh [options]
```

Key options:

- `--base-dir <path>`
- `--output-dir <name>`
- `--output-root <path>` (overrides `--output-dir`)
- `--dry-run | --apply`
- `--transfer-mode move|copy` (default: `move`)
- `--shortcut-type alias|symlink` (default: `alias`)
- `--skip-normalize`
- `--skip-humanize`
- `--verbose`

### `sort_pokemon_models.sh`

Usage:

```bash
./scripts/sort_pokemon_models.sh [options]
```

Key options:

- `--base-dir <path>`
- `--output-dir <name>`
- `--output-root <path>`
- `--dry-run | --apply`
- `--move | --copy | --transfer-mode move|copy`
- `--shortcut-type alias|symlink`
- `--verbose`

### `normalize_sorted_names.sh`

Usage:

```bash
./scripts/normalize_sorted_names.sh [options]
```

Key options:

- `--sorted-dir <path>`
- `--dry-run | --apply`
- `--shortcut-type preserve|alias|symlink`
- `--verbose`

### `humanize_sorted_names.sh`

Usage:

```bash
./scripts/humanize_sorted_names.sh [options]
```

Key options:

- `--sorted-dir <path>`
- `--dry-run | --apply`
- `--verbose`

### `build_project_photo_directory.sh`

Usage:

```bash
./scripts/build_project_photo_directory.sh [options]
```

Key options:

- `--sorted-dir <path>`
- `--output-dir <name>` (default: `_photo_directory`)
- `--output-root <path>` (overrides `--output-dir`)
- `--dry-run | --apply`
- `--link-mode hardlink|symlink|copy` (default: `hardlink`)
- `--manifest-mode append|rewrite` (default: `append`)
- `--replace`
- `--verbose`

## Output files

- `Sorted by Pokemon/_reports/sort_manifest.tsv`
- `Sorted by Pokemon/_reports/name_cleanup_project_map.tsv`
- `Sorted by Pokemon/_reports/name_cleanup_file_renames.tsv`
- `Sorted by Pokemon/_reports/name_humanize_internal_renames.tsv`
- `Sorted by Pokemon/_photo_directory/Directory.html`
- `Sorted by Pokemon/_photo_directory/_reports/photo_manifest.tsv`

## Contributing

1. Open an issue first for large behavior changes.
2. Keep dependencies native and script-first (no additional frameworks/tools without discussion).
3. Validate changes with `--dry-run` before `--apply`.
4. Include a small sample input/output tree in PR notes for behavior changes.
5. Update `README.md` and script `--help` text together when flags or defaults change.

## License

MIT. See [`LICENSE`](LICENSE).
