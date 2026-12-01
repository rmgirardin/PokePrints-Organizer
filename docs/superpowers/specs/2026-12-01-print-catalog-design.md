# PokePrints catalog

Pick a sculpt by its photos anywhere. On the MacBook, inspect its parts before opening the original in a slicer. The source collection may be on a disconnected drive. The contents of the NAS backup are unknown.

## Two ways to browse one catalog

The Mac owns the catalog. Search for a Pokémon, compare covers, and open a project to see the creator’s other photos and the original file tree. A diorama can belong to several Pokémon. A title, species correction, or cover selection belongs to the catalog and survives rescans.

The local project view adds a parts list. Select a part, rotate it, and zoom in. Keep the source filename and folder visible so the user can distinguish supported and unsupported variants. Count files separately from identifiable parts. When a format does not identify individual pieces, show what can actually be inspected. If a file cannot be previewed, keep it in the inventory and offer to open the original when available. Plate layout and slicing belong in the user’s slicer.

The private Cloudflare site is for browsing the last published catalog. It shows photos, project details, and a read-only file inventory. The model inspector runs only on the Mac. A published project links to the same stable project ID in the local catalog through **Open on this Mac**. The link targets a fixed loopback address on the device being used. Explain that the local app must be running and keep the published page available. Show this action on the Mac. On a phone, show the published project directly. Bind the local service to loopback and validate the requested host. The handoff may navigate to a project by ID only. Catalog edits and Finder actions require an explicit action in the local UI and a same-origin request.

## Storage and scanning

Keep the SQLite catalog, browsing photos, and generated geometry previews on the Mac’s internal storage. Source folders are read-only to the scanner. A disconnected drive still leaves the last completed inventory and cached previews available after quitting and reopening the app. Opening an original or revealing it in Finder requires that exact file to be accessible. For the first slice, preserve the mesh detail needed to see thin supports. Full-detail local previews are acceptable. Reuse previews for unchanged files. If storage fills, keep existing previews and inventory, and mark any new preview that could not be saved as unavailable offline.

For the first scanner, explicitly select a source and its layout. In a monthly download, the project is the folder under the month. In a previously sorted library, associate a resolved project shortcut with its target. Surface ambiguous folders and unresolved shortcuts for review. Keep independent folders distinct even if their names match. For a moved or renamed project, let the user reconnect the new folder to the existing ID, preserving corrections and published links. A confirmed backup can become an additional location on that same entry. Reconnecting moved folders and confirming backup locations both come after the first milestone. Until then a moved folder may appear as a new entry; the original entry and its corrections are retained.

Track each chosen source independently. Stage a scan before updating its inventory. A disconnected volume, interrupted scan, or unreadable subtree must preserve the previous complete scan. An item absent from a successful rescan of the same source can be marked missing while retaining its history and corrections.

## Publishing

Use an explicit **Publish catalog** action to send a snapshot to a private Cloudflare viewer, proposed for `/tools/pokeprints` on the family site. Allowlist the published fields: stable IDs, titles, Pokémon, project-relative filenames and folder structure, file metadata, publication time, and browsing photos. Original models, geometry previews, absolute local paths, and write or Finder actions stay on the Mac. Protect both inventory and photo requests with the site’s Access policy. Switch to the new snapshot only after its referenced assets are present. An interrupted upload leaves the previous snapshot usable. Retain photos referenced by either the active or previous snapshot during cleanup.

## Approach and first milestone

We considered a standalone local gallery, a shared web viewer with geometry available everywhere, and a local catalog with a hosted photo view. The last option fits how the user chooses prints. Local inspection works away from the drive, and the phone can show available designs while the Mac sleeps. It costs local storage for previews and requires publishing to refresh the remote catalog.

Start with a small synthetic project containing creator photos and two valid, distinguishable model parts. The designer and builder can choose the local runtime and rendering library. Begin with STL for the first working slice. Use real sample files to determine which 3MF variants to support next. Existing review fixtures can exercise folder layouts; their placeholder model bytes cannot validate rendering.

The first milestone is local. Save a title correction and scan twice. Require one project and the corrected title. Interrupt a scan and verify the earlier complete inventory survives. Rotate each part, disconnect the source, restart, and inspect both parts again without a network connection. Reconnect and reveal the exact original file. Compare source file hashes and paths before and after. For the publishing milestone, verify that a phone can browse photos while the Mac is off, that the upload contains no model or preview geometry, and that the Mac link opens the matching local project. Validate the scanner against a representative real folder when the drive is available.
