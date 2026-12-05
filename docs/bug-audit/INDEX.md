# Bug audit index — PokePrints Organizer

<!-- DERIVED FILE. Do not edit; run bug_audit.py build after changing
     canonical records. Canonical: passes.md (pass history; the latest
     Pass block holds health, coverage, and gaps at that audit)
     and BUG-*.md (one finding each). Read a BUG file only when its
     row is relevant to what you are working on. The HTML report is
     derived too; never read it during an audit.
     Verified rows show N/2 — how many distinct verifiers have signed. A
     Verified finding closes at 2. Dismissed findings close without signatures.
     Sign only work you checked yourself, under your own name. -->

No audit performed yet.
Audit confidence: Not assessed
Findings updated: 2026-12-04
Active findings: 24 (P0 3 · P1 6 · P2 14 · P3 1) · Awaiting countersign: 0 · Closed: 23

## Remaining areas from latest audit

Entire project. No audit performed yet.

## Active findings

- BUG-001 [P0 · Open] Cleanup can overwrite a printable part — Two parts with different contents can end up as one file after a successful cleanup. — `scripts/humanize_sorted_names.sh`, `scripts/humanize_sorted_names.sh`
- BUG-002 [P0 · Open] A gallery rebuild can delete the model library — A parent folder selected as gallery output loses the sorted library and unrelated files during replacement. — `scripts/build_project_photo_directory.sh`
- BUG-011 [P0 · Open] Normalization can replace an ordinary file with a shortcut — A regular file that shares its name with a project in another species folder can disappear. — `scripts/normalize_sorted_names.sh`, `scripts/normalize_sorted_names.sh`, `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`
- BUG-003 [P1 · Open] Sorting can move unrelated folders from the input tree — A run in a mixed folder can move unrelated data, including Git metadata, into `_Unmapped`. — `scripts/sort_pokemon_models.sh`
- BUG-004 [P1 · Open] Sorting can select its own output as an input project — A second import can try to move an existing sorted library into itself. — `scripts/sort_pokemon_models.sh`, `scripts/run_pokemon_pipeline.sh`
- BUG-005 [P1 · Open] A linked project loses its photo and file count in the gallery — A multi-Pokémon project appears empty when viewed under a species that links to it. — `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`
- BUG-006 [P1 · Open] Flattening a project removes the target of its shortcuts — A project named after its species can lose its secondary Pokémon shortcut during cleanup. — `scripts/humanize_sorted_names.sh`
- BUG-010 [P1 · Open] Retrying an interrupted move can leave a project without its shortcuts — A failed shortcut operation can leave a moved project with no usable record of what the organizer still needs to do. — `scripts/sort_pokemon_models.sh`
- BUG-012 [P1 · Open] A failed project rename removes working shortcuts — A cleanup can stop before it renames a project and still remove its existing links. — `scripts/normalize_sorted_names.sh`
- BUG-007 [P2 · Open] Different projects can display the same gallery photo — Two gallery cards can show one project's preview even though each source project has its own image. — `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`
- BUG-008 [P2 · Open] Recognized species spellings with accents or gender symbols land in Unmapped — Projects named `Flabébé` and `Nidoran♀` are missed even though their species are in the local catalog. — `scripts/sort_pokemon_models.sh`, `scripts/sort_pokemon_models.sh`, `scripts/sort_pokemon_models.sh`
- BUG-013 [P2 · Open] Cleanup renames files inside a custom gallery — An already published gallery inside the sorted tree can stop displaying previews after a cleanup. — `scripts/humanize_sorted_names.sh`, `scripts/normalize_sorted_names.sh`, `scripts/humanize_sorted_names.sh`
- BUG-014 [P2 · Open] The gallery advertises previews that a rebuild could not recover — The page can count a missing thumbnail as selected and show a broken image. — `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`
- BUG-015 [P2 · Open] A new batch can rename earlier projects or exhaust a variant name — Importing a second model under the same name can break references to the first project. — `scripts/normalize_sorted_names.sh`
- BUG-016 [P2 · Open] A repeated copy import duplicates the same models — Running a copy import twice can add a second full copy of every unchanged project. — `scripts/sort_pokemon_models.sh`
- BUG-017 [P2 · Open] The dry-run omits file renames and project removals — Someone following the quick start cannot inspect all the changes that will run on apply. — `scripts/run_pokemon_pipeline.sh`, `scripts/normalize_sorted_names.sh`, `scripts/humanize_sorted_names.sh`
- BUG-018 [P2 · Open] Matching can invent one species or discard another — The detected species can depend on the order of unrelated folder names. — `scripts/sort_pokemon_models.sh`
- BUG-019 [P2 · Open] Cleanup makes hidden Finder metadata visible — A project's `.DS_Store` can become a visible `Ds Store` file and count toward its gallery totals. — `scripts/normalize_sorted_names.sh`, `scripts/humanize_sorted_names.sh`, `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`
- BUG-020 [P2 · Open] Gallery ranking misses Color in underscore-separated filenames — A generic photo can win even when an explicitly labeled color preview exists. — `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`
- BUG-021 [P2 · Open] A flattened project containing only an OBJ disappears from the gallery — A model without a preview can vanish from the directory instead of receiving a no-image card. — `scripts/build_project_photo_directory.sh`
- BUG-022 [P2 · Open] Finder lookups can stall cleanup even in symlink mode — Sorting can stall while Finder creates an alias after a move. Cleanup and gallery scans can also wait on Finder while inspecting ordinary files. — `scripts/normalize_sorted_names.sh`, `scripts/sort_pokemon_models.sh`, `scripts/build_project_photo_directory.sh`, `scripts/build_project_photo_directory.sh`
- BUG-023 [P2 · Open] An empty later import erases the record of the previous batch — The only record linking an original month folder to a renamed project can disappear on the next run. — `scripts/sort_pokemon_models.sh`, `scripts/normalize_sorted_names.sh`, `scripts/humanize_sorted_names.sh`
- BUG-024 [P2 · Open] A capitalization-only project rename fails on a standard Mac volume — A change in capitalization can stop cleanup and remove a working shortcut to the project. — `scripts/normalize_sorted_names.sh`
- BUG-009 [P3 · Open] Running either cleanup preview creates a reports folder — A dry-run changes the tree even when there are no projects to rename. — `scripts/normalize_sorted_names.sh`, `scripts/humanize_sorted_names.sh`

## Awaiting countersign

Verified, but not yet signed by 2 distinct verifiers.

(none)

## Closed

- BUG-037 [P1 · Verified · 3/2 codex,claude,gemini] A network drive inode change can split an entire catalog into duplicate projects — After a network remount, a full scan can allocate new IDs to existing projects and strand browser corrections and published links on missing entries. — `catalog/library.py`
- BUG-045 [P1 · Verified · 3/2 codex,claude,gemini] PhotoVault cannot create project metadata templates — Initial setup fails before it can carry a saved correction into a new project metadata file. — `catalog/metadata.py`
- BUG-026 [P2 · Verified · 2/2 codex,claude] Existing archive projects are missing from their Pokémon groups — Nine existing projects appeared under Unassigned. Searching the local catalog for Suicune did not return either Suicine model. — `catalog/library.py`
- BUG-027 [P2 · Verified · 2/2 codex,claude] Saved species aliases split projects across duplicate groups — Editing a tag to NidoranF hides the project from its canonical group. — `catalog/app.py`
- BUG-028 [P2 · Verified · 2/2 codex,claude] Viewer code downloads again on each project visit — Every new Parts page transferred the 2.2 MB viewer. Chromium also kept a second browser-cached copy of a 100 MB model. — `catalog/app.py`
- BUG-029 [P2 · Verified · 2/2 codex,claude] Opening Parts starts a large preview before a part is chosen — A 100 MB fixture stalled Chromium for 584 ms while opening the parts list. An explicit load is appropriate for a preview of that size. — `catalog/web/app.js`
- BUG-030 [P2 · Verified · 2/2 codex,claude] Concurrent thumbnail requests start duplicate Mac conversions — Four simultaneous cold requests for the same thumbnail launched redundant conversions. A species page can queue dozens of thumbnails. — `catalog/app.py`
- BUG-031 [P2 · Verified · 2/2 codex,claude] A failed asset stream can write a second HTTP response — An I/O failure after a successful response header can append an error response to the partial file. — `catalog/app.py`
- BUG-032 [P2 · Verified · 2/2 codex,claude] A delayed save can label the preview with the wrong part — Changing components while a saved edit refreshes the project can make the dropdown name a different part than the rendered model. — `catalog/web/app.js`
- BUG-033 [P2 · Verified · 2/2 codex,claude] A cached model keeps outdated original-file actions after a save — The browser can offer to open or reveal a missing original while its cached model remains visible. — `catalog/web/app.js`
- BUG-034 [P2 · Verified · 3/2 codex,claude,gemini] Interrupted initialization leaves an unreadable metadata file — A failed template write blocks subsequent imports and initialization until the partial file is removed by hand. — `catalog/library.py`
- BUG-035 [P2 · Verified · 3/2 codex,claude,gemini] Metadata refresh can clear a correction when a project moves — A folder change during reload can remove a cached correction. During initialization a later replaced folder can also leave earlier templates written before validation fails. — `catalog/library.py`
- BUG-036 [P2 · Verified · 3/2 codex,claude,gemini] Initializing portable corrections can hide a concurrent saved edit — The browser can report a saved correction while initialization copies an older value into the project's authoritative field. — `catalog/library.py`
- BUG-041 [P2 · Verified · 3/2 codex,claude,gemini] Reloading metadata silently discards unsaved browser edits — An editor can lose a draft title, species correction or cover by reloading the project file before saving. — `catalog/web/app.js`
- BUG-042 [P2 · Verified · 3/2 codex,claude,gemini] Metadata reload cannot explain a disconnected drive or moved folder — The editor reports a generic missing file for a disconnected drive or moved project, hiding how to recover its corrections. — `catalog/library.py`
- BUG-043 [P2 · Verified · 3/2 codex,claude,gemini] Reloading a hand-edited correction can silently ignore it — A misspelled field can clear a prior correction while reload reports success. A valid photo entered with a ./ prefix can silently fall back to another cover. — `catalog/metadata.py`
- BUG-044 [P2 · Verified · 3/2 codex,claude,gemini] A locked title can prevent saving an unrelated browser correction — A multiline portable title can block saving an editable species correction with a false conflict. — `catalog/web/app.js`
- BUG-046 [P2 · Verified · 3/2 codex,claude,gemini] Pre-supported slicer projects have no Open file action — Opening a CHITUBOX or Lychee original required an extra Finder round trip for files already in the project inventory. — `catalog/app.py`
- BUG-047 [P2 · Verified · 2/2 codex,claude] Invalid inventory references can leave new metadata templates behind — Initialization could create templates in earlier project folders before reporting a missing photo, shared file, or member file in a later project. — `catalog/library.py`
- BUG-025 [P3 · Verified · 2/2 codex,claude] Rescanning a removed photo leaves its thumbnail on the Mac — A project photo removed during a successful rescan can leave a smaller local copy after the catalog releases the full-size photo. — `catalog/library.py`, `catalog/app.py`
- BUG-038 [P3 · Verified · 3/2 codex,claude,gemini] The private metadata file can appear in a published inventory — The gallery can list the metadata filename and size as project content, including when exporting an older cached inventory. — `catalog/library.py`
- BUG-039 [P3 · Verified · 3/2 codex,claude,gemini] Invalid Unicode in a correction can hide which file needs repair — During a bulk import the error can omit the path of the metadata file preventing updates. — `catalog/metadata.py`
- BUG-040 [P3 · Verified · 3/2 codex,claude,gemini] Reloading project metadata waits silently for a full scan — An interactive reload can wait for a lengthy archive scan before responding. — `catalog/library.py`
