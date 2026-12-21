# Music tools

Every reusable script for getting music from Soulseek, qBittorrent and YouTube into the Plex library lives here. The workflow that uses them is the `curating-music-for-plex` skill (`~/.cursor/skills/curating-music-for-plex/SKILL.md`); the house rules are in `../AGENTS.md`.

Links point here from the places the workflow calls them, so the old commands keep working:

- `complete/flac2aac.sh`, `complete/yt-audio.sh`, `complete/yt-audio.py`, `complete/yt_album.py`
- `~/.cursor/skills/curating-music-for-plex/scripts/merge_batch.py` and `sync_batch.py`

Python scripts run with the system `/usr/bin/python3` and load mutagen from `~/Library/Python/3.9/lib/python/site-packages`. `yt-audio` and `fixtrailer.py` use their own `.venv/` in this folder. `flac2aac.sh` and the YouTube tools need Homebrew `ffmpeg` (with AudioToolbox) and `yt-dlp`.

## By workflow step

| Step | Tool | What it does |
|---|---|---|
| 1. Inventory | `inv.py [dir]` | One line per folder with audio: count, formats, bit depth or bitrate, artist, album, year |
| 1. Inventory | `flaccheck.py <dir>` | Per FLAC: OK, TRAILER (junk after the last sample) or TRUNC (audio cut short) |
| 1. Inventory | `fixtrailer.py <file.flac>...` | Removes junk after the last sample, keeps tags and art, replaces the file only when the audio is identical |
| 3. Curate | `stage_release.py <src> <batch> <albumartist> "<sub/[YYYY] Folder>" <itunesId> <country> [--source-cover] [--dry]` | Moves one release into the batch with iTunes tags, titles, totals, discs, guests and a 1200 px cover. Lists tracks that don't match the store |
| 3. Curate | `dzplan.py <inv.txt> <plan.json>` | Drafts a `build.py` plan by matching each inventoried folder on Deezer |
| 3. Curate | `build.py <plan.json> [--apply]` | Stages many releases from one plan: renames, tags, years, Deezer art, parks the listed losers |
| 4. Art | `fixcovers.py <batch>` | Gives every release folder without `cover.jpg` art from Deezer, then iTunes |
| 5. Convert | `flac2aac.sh <jobs> <dir>` | Lossless to AAC (true VBR q1) in place; deletes a source only after a 0.10 s length check. Docs: [flac2aac.md](flac2aac.md) |
| 5. Convert | `redownload.py <batch> [--apply]` | After the converter: lists the lossless files it refused (damaged sources), and moves them to `../Redownload/` |
| YouTube | `yt-audio.sh [-o dir] <url>...` | Original audio of a link as `.opus` or `.m4a`, tagged, never re-encoded. Docs: [yt-audio.md](yt-audio.md) |
| YouTube | `yt_album.py <itunesId\|dz:deezerId> <country> <batch> [n=videoId...] [--dry]` | A whole release from YouTube, tagged with catalogue art. Flags `??` picks from other channels and `~~` lengths to trim |
| 7. Share | `sync_batch.py "Ready N" "/Volumes/Shared/QBitTorrent/Ready N"` | Copies a batch to the share, matching names by NFC (openrsync fails on accents). Safe to rerun |
| 9. Merge | `merge_batch.py <share batch> [--apply]` | Dry run, then the merge into `/Volumes/Shared/Music`; refuses collisions, verifies, logs the batch in the skill's `merged-batches.txt` |
| 9. Merge | `yt_sourced.py <share batch> [--append]` | Lists the batch's YouTube tracks for `youtube-sourced-to-upgrade.txt`; `--append` adds the new lines. Run before the merge |
| Plex | `plexq.py [-X PUT\|POST] <path>...` | Plex API requests over `ssh nas`; the token is read on the NAS and never printed |
| Plex | `plexbulk.py < paths.txt > out.jsonl` | Many Plex GETs in one ssh session |
| Plex | `plexposter.py < lines` | Uploads the largest cover in each listed folder as the Plex poster for a ratingKey |

## Typical batch

```bash
cd "/Users/helder.goncalves/Soulseek Downloads"
/usr/bin/python3 tools/inv.py complete/<peer>
/usr/bin/python3 tools/stage_release.py "complete/<peer>/<album>" "Ready N" "<Artist>" "[YYYY] <Album>" <itunesId> us --dry
cd complete && ./flac2aac.sh 8 "../Ready N" && cd ..
/usr/bin/python3 tools/redownload.py "Ready N" --apply
/usr/bin/python3 tools/sync_batch.py "Ready N" "/Volumes/Shared/QBitTorrent/Ready N"
python3 tools/merge_batch.py "/Volumes/Shared/QBitTorrent/Ready N"
/usr/bin/python3 tools/yt_sourced.py "/Volumes/Shared/QBitTorrent/Ready N" --append
python3 tools/merge_batch.py "/Volumes/Shared/QBitTorrent/Ready N" --apply
```

Writing to `/Volumes/Shared` needs the full-permission shell.
