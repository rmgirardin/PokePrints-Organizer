# PokePrints recovery

The recovered working library went live on PhotoVault on December 4, 2026. It contains 8,839 distinct files across 55 month folders. All 8,839 files passed a SHA-256 read-back on PhotoVault.

## Library and archives

- The working library is at `/Volumes/PhotoVault/MyPokePrints`, organized as `YYYY-MM / Project`. The Mac working copy was moved to Trash after the PhotoVault library was verified.
- The original packages are at `/Volumes/PhotoVault/MyPokePrints Recovery 2026-12-02/Originals`. They include creator attachments, Drive ZIPs, direct-message release archives, and TAR files of Patreon gallery images.
- The local recovery records are in `Recovery and Migration 2026-12-02` in the Organizer checkout. `Library manifest.tsv` records the kept path, size, SHA-256, and source for each file. `Duplicate locations.tsv` maps omitted copies to their kept paths. The detailed coverage and comparison inventories are under `PhotoVault Recovery/Inventory`.

## Download coverage

| Source | Verified files | Listed files |
| --- | ---: | ---: |
| Drive folders linked in Patreon direct messages | 9,579 | 9,579 |
| Drive folders linked from Patreon posts | 480 | 480 |
| Patreon post gallery images | 1,080 | 1,080 |

The 56 direct-message folder archives cover all 9,579 listed files and account for 210.8 GB of original content. The Welcome Pack link appeared in both a direct message and a post. The post-linked count includes it once. A working direct-message link supplied the August 2026 release.

The Patreon profile displayed 332 posts. The accessible inventory covered 328 posts through the launch announcement. The four remaining posts and the creator's separate Cults storefront are outside the verified coverage.

## Comparison and migration

We compared the recovered files in both directions against the prior Mac `02 Sorted` and `03 Organized` collections and the old PhotoVault library. The comparison used SHA-256 for files and supported archive members. We kept byte-distinct variants even when the filenames matched.

The old rename logs identified eight collisions. Of the 16 variants checked, eight matched files in the older collections and eight were recovered from creator packages.

| Release | Project | Recovered part or variant |
| --- | --- | --- |
| April 2023 | Egg Blastoise | Blastoise with egg |
| April 2023 | Tamagotchi Eeveelutions Part 2 | Pre-supported front, back, pin, and stand |
| April 2025 | Easter Charizard | Egg Charizard |
| April 2025 | Quagsire and Magikarp | Resin model |
| April 2025 | Spring Scorbunny | Pre-supported watering Scorbunny |

The comparison also found 26 older model or slicer files without an exact match in the new downloads. All 26 are in `Possible Variants` folders under six matching projects. The working library omits 2,412 byte-identical copies from the recovered files and keeps the newer release's copy when identical files appear across releases.

After the new PhotoVault library passed its checksum check, we removed the previous PhotoVault library and the earlier extracted snapshot. The snapshot audit matched all 3,447 files to recovered content.
