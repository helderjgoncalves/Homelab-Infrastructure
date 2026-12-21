---
name: curating-music-for-plex
description: Curates any folder of music into Hélder's Plex library at /Volumes/Shared/Music. It dedupes against the library one artist at a time, renames to the library layout, fixes tags, years and cover art, retires superseded library albums, and merges without overwriting. Sources include Soulseek's complete/ folder, qBittorrent downloads, YouTube rips and folders the user points at, and it also tidies artists already in the library. Use when the user asks to organize, prepare, curate, dedupe, retag or merge music ("merge into main"), mentions a Ready batch, complete/, Soulseek, qBittorrent, Plex or Plexamp library tidying, missing years or bad art, or converting FLAC to AAC.
disable-model-invocation: true
---

# Curating music for the Plex library

The library is huge and lives on an SMB share. Every step works on **the artists in front of you only**. Never walk the whole library.

## Locations

| What | Path |
|---|---|
| Library (Mac, SMB) | `/Volumes/Shared/Music` |
| Library (NAS shell) | `ssh nas`, `/share/Shared/Music` |
| House rules, read first when mounted | `/Volumes/Shared/QBitTorrent/AGENTS.md` |
| Tools and their docs | `/Users/helder.goncalves/Soulseek Downloads/tools/` (README.md indexes them) |
| Damaged files awaiting a new download | `/Users/helder.goncalves/Soulseek Downloads/Redownload/` |
| Retired library albums | `/Volumes/Shared/QBitTorrent/_ToDelete/<reason>/` |
| qBittorrent staging (`incomplete/` is off limits) | `/Volumes/Shared/QBitTorrent/` |
| Soulseek downloads, one folder per peer | `/Users/helder.goncalves/Soulseek Downloads/complete/` |
| Soulseek active transfers, never touch | `/Users/helder.goncalves/Soulseek Downloads/downloading/` |
| Local losers | `/Users/helder.goncalves/Soulseek Downloads/ToDelete/<reason>/` |

Mount the share when `/Volumes/Shared` is missing:
`osascript -e 'mount volume "smb://hgo@NASHome._smb._tcp.local/Shared"'`

## Sources and where the batch goes

The work is the same for every source. Only the input and the staging folder change.

| Source | Staging batch | Losers |
|---|---|---|
| Soulseek `complete/` | New local `Ready N` beside `complete/` | Local `ToDelete/` |
| qBittorrent download on the share | Curated in place under `QBitTorrent/` | `QBitTorrent/_ToDelete/` |
| YouTube rips from `yt-audio.sh` | Into the current batch, as singles or onto their real albums | Same as the batch |
| Any folder the user names | New `Ready N` beside it, unless the user says otherwise | `ToDelete/` beside it |
| Artists already in the library | In place, only the named artists | `QBitTorrent/_ToDelete/<reason>/` |

`Ready N` numbering is shared across all sources. The last line of [merged-batches.txt](merged-batches.txt) is the highest merged batch, so the open batch is that `N` plus one, unless a higher local `Ready N` already exists. `merge_batch.py --apply` appends the line; never edit the number into this file by hand. Use one batch per merge: everything prepared until the user says "merge" goes into the open batch, even after it was copied up. Upload each addition into the same `Ready N`, rerun the dry-run, and tell the user to rescan if it landed after their scan 1. Only a merged batch is closed; the next work starts `Ready N+1`.

## Hard rules

1. **Never recursively walk `/Volumes/Shared/Music`.** One `os.listdir` of the top level (about 3,000 artist names) is fine. After that, open only the artist folders that match the batch. A full walk hangs the SMB share.
2. **One stage per request.** Curate (with its closing conversion), prepare, and merge each run only when the user asks for that stage. "Merge into main" is the merge request.
3. **Never write to the share without an explicit request in the current message.** A Mac-side batch is curated locally.
4. **Never delete as a shortcut.** Losers move to a `ToDelete` folder. The converter deleting a source after a verified encode is the only exception.
5. **No transcoding while curating.** Lossless stays lossless through steps 1 to 4, so dedupe decisions see the real source. Converting comes once the batch is organized (step 5). Lossy is never re-encoded.
6. **Off limits:** Soulseek `downloading/`, qBittorrent `incomplete/`, `@Recycle/`, and the Dockge/Docker stacks under `/srv/stacks/`.
7. Keep helper scripts in `/tmp`, never inside music folders. Never rerun an old `/tmp` script on a new batch, because its paths and moves are already spent.
8. **Quality order, best first:** lossless; any AAC (store or true VBR from lossless), MP3 CBR at 256 kbps and above, or MP3 VBR V0/V1; YouTube Opus; MP3 CBR below 256 kbps or VBR V2 and lower. Rank by encoding, never by average bitrate alone: true VBR AAC and V0 MP3 often average under 256 kbps and still rank in the second tier (mutagen `info.bitrate_mode`, LAME preset). A copy only replaces one ranked lower. YouTube is a fallback: for a YouTube mix, list the albums first so the user can try Soulseek, and download from YouTube only what is missing there or wanted right away. YouTube-sourced library tracks are listed in `/Volumes/Shared/QBitTorrent/youtube-sourced-to-upgrade.txt`; a better copy arriving later replaces them at prepare, and the line comes off the list.
9. **Spend tokens carefully.** Use one script per step that prints a compact summary, not a tool call per file. Do no checks that a later step already does, such as integrity tests, which the converter covers. Print only exceptions and counts, never full listings of healthy files.

## Workflow

Copy this checklist and track it:

```
- [ ] 1. Inventory the source
- [ ] 2. Match its artists against the library (top-level names only)
- [ ] 3. Curate into the staging batch, park losers
- [ ] 4. Tags, years, cover art
- [ ] 5. Convert the batch's lossless to AAC, if it has any
- [ ] 6. Report and stop
--- only when asked ---
- [ ] 7. Batch reaches the share (user copies a Mac-side batch)
- [ ] 8. Prepare: retire superseded library albums, user runs Plex scan 1 and empties trash
- [ ] 9. Merge, user runs Plex scan 2
```

### 1. Inventory

Group audio by album folder. For each group, read with mutagen: artist, albumartist, album, date, track, disc, duration, codec, sample rate, bit depth, bitrate, and embedded art size. Skip 0-byte or truncated audio, and lyrics files whose audio has not arrived. When two sources hold the same album, compare them before keeping either. Do not integrity-test files while curating. The converter in step 5 catches damage.

### 2. Match the library

`os.listdir("/Volumes/Shared/Music")`, then fold each name: NFC, strip accents, casefold, and drop every non-alphanumeric character. Match the batch's artists by **exact folded equality**. The only extra match allowed is a prefix of at least two words (`El Gran Combo` vs `El Gran Combo de Puerto Rico`), and the exact folder wins when both exist. Never substring-match: `napa` in `ninapastori`, `Well` in `Rockwell`, P!nk vs Pink Floyd. `P!nk` folds to `pnk`.

For each matching artist only, list its album folders and audio (`os.walk` on that artist, with an `onerror`). Reuse the library's exact spelling, accents and case included (`Karlos Rosé`, `JENSEN`, `Kings Of Leon`).

### 3. Curate

Layout, from `AGENTS.md`:

```
Artist/
  [YYYY] Album/NN. Title.ext + cover.jpg
  [YYYY] Album/Disc 1/NN. Title.ext   (cover.jpg stays on the album folder)
  Singles/[YYYY] Title/01. Title.ext
  Other/  Live/  Bootlegs/
Various Artists/[YYYY] Compilation/NN. Performer - Title.ext
```

- Track names have no artist prefix, except under `Various Artists/` and `Soundtracks/`.
- The user's rule: avoid `Various Artists/` and `Soundtracks/` unless the compilation's music is unique to it (an original score, songs recorded for it). A soundtrack or compilation of existing songs is split: a song the library already has is dropped, or swapped into the library album when the incoming copy is better (taking that file's album tags and art); every other song becomes `Performer/Singles/[original year] Title`, with the original release's year and cover, never the compilation's.
- Unsafe characters: album folders use `-` for `:` and `/`, and drop `"`. Two different recordings whose folder names fold to the same text (classical especially) get the performer added, such as `(Rostropovich)`, or the merge refuses the second. Track filenames use `_` for `? * : /`, drop `< > | "`, and strip a trailing `_`. Tags keep the real characters.
- No format tags in folder names (`[FLAC]`, `[24-96]`, catalogue numbers). Subcategory folders never repeat the category: `Singles/[2024] Song`, not `(Single)`. EPs keep `(EP)` in the folder name only.
- **One artist folder.** `albumartist` is the primary billed act only, and it must equal the folder name or Plex splits the album. A track number or year that differs within an album also splits it. Guests go in the track artist (`Primary feat. Guest`) and in the title (`Song (feat. Guest)`), folded into one parenthesis. The folder artist is the billed name that already has a library folder, else the first billed. A band with `&` in its name is one act (`Antonio Carlos & Jocafi`). An explicit `ft.` means the left side leads. With 3 or more credits, stay with the first billed.
- A single track whose album tag differs from its title, numbered N/M with M ≥ 3, goes on that album with its real number, as a partial album. It is not a fake single.

Decisions, from `AGENTS.md`:

- **Same recording** means the same folded title (without `feat.` or remaster suffixes) and a duration within about 1 to 1.5 s. Every track of an album a few seconds off means a different edition, so keep both. Studio vs live, remix, acoustic, demo, or duet: keep both.
- **Format** default is FLAC > AAC > MP3 > Opus, but compare actual quality. A 260 kbps ffmpeg AAC does not beat a 320 kbps LAME MP3. Never replace library AAC or FLAC with an MP3.
- The user's rule, verbatim: "when is already in library as aac just move it to delete as we already have it. the opus ones will be replaced by aac after flac conversion." An incoming copy of a library AAC is parked. An incoming lossless copy of a library Opus or MP3 album is kept, and it replaces that album at prepare time.
- Twins of one master at different rates (24-bit/192 vs 16-bit/44.1): keep the 24-bit one. Both become the same kind of AAC, and the master is the better source.
- YouTube rips (`(Official Video)`, `(Video Oficial)`, opus with a `purl` tag): if the library already has the song in a better format, park the rip. Otherwise keep it, trim the leading and trailing silence, and retag it from the catalogue.
- Mills (PMEDIA, DJ pools, blog dumps): harvest only the unique tracks onto their real albums, then park the mill. Official compilations stay under `Other/`. Copy originals out of them, never move.
- EPs stay whole when they have at least one unique track.

Park extra copies in `ToDelete/<batch>-extra-copies/` and library duplicates in `ToDelete/<batch>-already-in-library/`. Leftover covers, logs, cues, and `.m3u` files go to a `leftover-clutter/` subfolder. When the source is empty of audio, remove only empty folders. Every time you clear anything out of `complete/`, delete every folder in `complete/` left empty (or holding only `.DS_Store` or `@eaDir`), from the deepest up to the peer folder, and never the folders of downloads still arriving in `downloading/`. The tool links in `complete/` stay: `flac2aac.sh`, `yt-audio.*`, `yt_album.py`.

### 4. Tags, years, art

- Every folder needs a real year. `[0000]` is a todo. Look the release up on the iTunes Search API, falling back to Deezer, and pick by artist, title fold, and duration. See [reference.md](reference.md).
- One `cover.jpg` per album, at least 5 KB, square catalogue art. Replace YouTube frames (1280×720, 640×480). Embed the same JPEG when the files have none.
- When nothing matches safely, leave it and say so. Never stamp an album cover on a different recording.

### 5. Convert, once the batch is organized

When the organized batch holds FLAC (or other lossless), run the converter on it as the last curating step, before the batch is copied up. Point it at the batch only, never at the library or `complete/`:

```bash
cd "/Users/helder.goncalves/Soulseek Downloads/complete" && ./flac2aac.sh 8 "../Ready N"
```

It needs ffmpeg with AudioToolbox, so run it outside the sandbox. It converts lossless only, to AAC in true VBR at q1, and deletes each source only after a 0.10 s length check. Encodes are VBR only. Never use CBR, ABR, or CVBR, and never chase a bitrate number such as Plexamp's badge. The sample rate is chosen per file: the 44.1 family stays at 44.1, and 48/96/192 lands on 48. Details are in `tools/flac2aac.md`. Never loosen the length check.

Only when the converter prints `[✗]` for a file (an encode error or a length mismatch, original kept) is the source damaged. For those files only, look in this batch's `ToDelete/<batch>-extra-copies/` and `ToDelete/<batch>-already-in-library/` for the same folded title within about 1 s:

- **Lossless copy:** move it in under the damaged file's name, copy the tags and art, park the damaged file in `ToDelete/<batch>-damaged/`, and rerun the converter on that album folder only. A second `[✗]` means that copy is damaged too.
- **Lossy copy only:** use it as the track and park the damaged file. If it sits in `already-in-library`, just park the damaged file, because the library has the song.
- **No copy:** move it to `Redownload/` with `tools/redownload.py "Ready N" --apply`, so the batch merges without it, and list it for a re-download.

Library FLAC from batches merged before this step existed is converted only when the user asks.

### 6. Report and stop

Lead with the batch name and the audio count, how many files were converted, which damaged files were swapped for a parked copy, and which still need a re-download. Say what was parked and why. List anything left undated, mis-arted, or uncertain. Do not copy, prepare, or merge until asked.

### 7. The batch reaches the share

A Mac-side batch is copied up by the user, to `/Volumes/Shared/Ready N` or `/Volumes/Shared/QBitTorrent/Ready N`. Work on that copy from here on. When the user asks to merge a batch that is still only on the Mac, that request covers the copy: `/usr/bin/python3 ~/.cursor/skills/curating-music-for-plex/scripts/sync_batch.py "Ready N" "/Volumes/Shared/QBitTorrent/Ready N"`, then merge from the share copy so the merge is a rename. Leave the local copy and say so. Do not use `rsync`: macOS ships openrsync, which fails on accented names because the share stores them as NFD and openrsync looks them up as NFC. `sync_batch.py` matches names by NFC, copies only missing or resized files, and is safe to rerun. The same applies to shell `mv`/`ls` on an accented share path: resolve the name through `os.listdir` in Python.

### 8. Prepare, only when asked

For each batch artist that already has a library folder, compare album by album. Move a library album to `_ToDelete/Music-replaced-by-<batch>/<Artist>/<album>` only when the incoming album is the same recording, at equal or better quality, and not a shorter tracklist. Remove an artist folder only if it ends up empty. Never lose quality: compare codec and bitrate first. Follow the quality order in rule 8; when the library copy ranks higher, move it into the incoming album with the album's tags and art, and park the incoming copy. Then the user runs **Plex scan 1** and empties the trash. The batch stays where it is.

### 9. Merge, only when asked

Run the bundled script. It prints the plan, and it moves only with `--apply`:

```bash
python3 ~/.cursor/skills/curating-music-for-plex/scripts/merge_batch.py "/Volumes/Shared/Ready N"
python3 ~/.cursor/skills/curating-music-for-plex/scripts/merge_batch.py "/Volumes/Shared/Ready N" --apply
```

The script moves a new artist folder whole. For an existing artist it moves only the albums the library lacks, and it moves albums inside an existing `Singles/`, `Other/`, `Live/`, or `Bootlegs/` rather than the subcategory itself. For an album that already exists, it adds only the new tracks and refuses any filename collision. It stops before moving anything when there is a conflict, verifies by recounting only the moved trees, and removes the batch folder only when no audio is left.

Then the user runs **Plex scan 2**.

## A YouTube link ("get this music and its album")

1. `yt-dlp -J --no-playlist <url>` for title, channel, `artist`, `album`, `release_date` and description. Topic uploads ("Provided to YouTube by …") carry the real metadata. A description naming an EP or album means fetch the whole release.
2. Find the release on iTunes (`country=PT` for Portuguese-language acts). Several unrelated acts share names (there are at least four "Maninho"s), so pick by the release that holds this song. A song that is also on an album goes onto the album; skip the earlier single of the same recording.
3. When the stores sell the tracks only as singles but the artist's YouTube playlist calls them an EP or album, file the playlist's tracklist as that release and tell the user. Cross-check every pick against the artist's official playlist.
4. Album: `cd complete && /usr/bin/python3 yt_album.py <collectionId> <country> "../Ready N" --dry`. Override any line flagged `??` with `n=<videoId>` from the official playlist, then run it without `--dry`. Single track: `yt-audio.sh -o /tmp/<dir> <url>`, then tag and place it per the layout.
5. Trim every track flagged `~~` or longer than the store length by more than 1.5 s, as in [reference.md](reference.md). A music-video intro of room sound is not silence at −50 dB: look at the RMS per half second and cut where the music jumps in, so the length lands within about 0.5 s of the store's.
6. Add the merged tracks to `youtube-sourced-to-upgrade.txt` at merge time (rule 8): `tools/yt_sourced.py "<share batch>" --append`, before `merge_batch.py --apply`.

Delegating: a single link is cheaper to do directly than to brief. Hand a subagent (Sonnet) only bulky, parallel, mechanical work, such as several albums at once, with the exact URLs, target paths and tags, and verify its result before reporting.

## Working on artists already in the library

Same rules, applied in place. Open only the named artists. Retag, rename, and fix art there. Move any loser to `QBitTorrent/_ToDelete/<reason>/`, never delete it. Tell the user when a Plex scan is needed.

## Tools

Every reusable script lives in `/Users/helder.goncalves/Soulseek Downloads/tools/`, indexed by workflow step in its `README.md`. Read that README before writing a new helper: most steps already have one. A new reusable script goes there with a usage header and a README row; one-offs stay in `/tmp`.

| Tool | Use |
|---|---|
| `inv.py`, `flaccheck.py`, `fixtrailer.py` | Inventory a source; find and fix FLAC with trailing junk or cut-off audio |
| `stage_release.py` | One release into the batch, tagged, titled and covered from iTunes (`--dry` first) |
| `dzplan.py` + `build.py` | Many releases at once from a Deezer-matched plan |
| `fixcovers.py` | Missing `cover.jpg` in a batch |
| `flac2aac.sh` | Lossless to AAC, true VBR q1 only, in place, after a length check |
| `redownload.py` | After the converter, moves the damaged lossless files it refused to `Redownload/` |
| `yt-audio.sh`, `yt_album.py` | A YouTube track, or a whole store release from YouTube |
| `sync_batch.py` | Copies a Mac `Ready N` to the share, NFC-safe and resumable |
| `merge_batch.py` | Dry-run, then `--apply` merge into the library. Logs the batch in `merged-batches.txt` |
| `yt_sourced.py` | The batch's YouTube tracks as lines for `youtube-sourced-to-upgrade.txt` (`--append`) |
| `plexq.py`, `plexbulk.py`, `plexposter.py` | Plex API calls over `ssh nas` |

`complete/` keeps links to `flac2aac.sh`, `yt-audio.*` and `yt_album.py`, and this skill's `scripts/` keeps links to `sync_batch.py` and `merge_batch.py`, so the commands above still work. `/Volumes/Shared/QBitTorrent/tools/` is an older share copy.

## Reporting to the user

Write plain sentences for someone who stepped away. Say how many tracks moved, what replaced what, and what went in imperfect: undated, a different edit, or an odd artist name. Never claim a library change that a verification step did not show.

## More detail

- Tagging code, art lookups, trimming YouTube rips, Plexamp questions, and macOS/SMB pitfalls: [reference.md](reference.md)
