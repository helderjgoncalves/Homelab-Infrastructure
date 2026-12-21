# Reference

## Python and mutagen

The system Python with the user site-packages has mutagen 1.47:

```python
import sys
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
```

Run it with `/usr/bin/python3`. `complete/.venv` also has mutagen. Plain `python3` from Homebrew may not.

Read with `mutagen.File(path, easy=True)`, which returns lists of strings. Write with the format-specific classes below. Always pass one clean string, never a joined multi-value string with NUL characters.

### FLAC and Opus (Vorbis comments)

```python
from mutagen.flac import FLAC          # or: from mutagen.oggopus import OggOpus
a = FLAC(path)
a["title"] = [title]; a["artist"] = [artist]; a["albumartist"] = [albumartist]
a["album"] = [album]; a["date"] = [year]; a["tracknumber"] = [f"{n}/{total}"]
a["discnumber"] = ["1"]
a.save()
```

`k in tags` on Vorbis comments can raise `ValueError`. Wrap it.

### Opus cover art

OggOpus has no `.pictures`. The art is the base64 `metadata_block_picture` comment:

```python
import base64
from mutagen.flac import Picture
pic = Picture(); pic.type = 3; pic.mime = "image/jpeg"; pic.desc = "Cover"; pic.data = jpeg
a["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
# read: Picture(base64.b64decode(a["metadata_block_picture"][0])).data
```

For YouTube rips, call `a.delete()` first to drop the description, synopsis, and `purl` tags.

### MP3 (ID3 frames)

```python
from mutagen.id3 import ID3, ID3NoHeaderError, APIC, TALB, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK
try: t = ID3(path)
except ID3NoHeaderError: t = ID3()
t["TIT2"] = TIT2(encoding=3, text=title); t["TPE1"] = TPE1(encoding=3, text=artist)
t["TPE2"] = TPE2(encoding=3, text=albumartist); t["TALB"] = TALB(encoding=3, text=album)
t["TDRC"] = TDRC(encoding=3, text=year); t["TRCK"] = TRCK(encoding=3, text=f"{n}/{total}")
t["TPOS"] = TPOS(encoding=3, text="1")
t.delall("APIC"); t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=jpeg))
t.save(path)
```

EasyID3 rejects lists with `TypeError: not a Frame instance`. Use frames.

### M4A

```python
from mutagen.mp4 import MP4, MP4Cover
a = MP4(path)
a["©nam"] = [title]; a["©ART"] = [artist]; a["aART"] = [albumartist]; a["©alb"] = [album]
a["©day"] = [year]; a["trkn"] = [(n, total)]; a["disk"] = [(1, 1)]
a["covr"] = [MP4Cover(jpeg, imageformat=MP4Cover.FORMAT_JPEG)]
a.save()
```

## Catalogue lookups

iTunes, the first choice:

```
https://itunes.apple.com/search?term=<artist title>&entity=song&limit=5
```

Use `artistName`, `trackName`, `collectionName`, `releaseDate`, `trackTimeMillis`, and `artworkUrl100`. For art, replace `100x100bb` with `600x600bb`. Bursts can get 429 or 403, so pace the requests. Try spelling variants: the Myriiam single is listed as `#Eusouminha`, not "Eu Sou Minha".

Deezer, the fallback: `https://api.deezer.com/search?q=<artist title>` (unquoted. The quoted `artist:"…"` form often returns nothing) and `/album/{id}`. `cover_xl` is a 1000 px JPEG. Track order in `/album/{id}` is the array order, and durations are in seconds.

Discogs works without a key when a User-Agent is sent, at about 25 requests per minute. Good for old vinyl singles.

Accept a match only when the artist matches and the duration is within a few seconds. Check that a download starts with `FF D8 FF` and is larger than about 15 KB before writing it.

## Trimming a YouTube rip

```bash
ffmpeg -hide_banner -vn -i "$f" -af silencedetect=noise=-50dB:d=0.4 -f null - 2>&1 | rg silence_
ffmpeg -hide_banner -y -i "$f" -ss <music start> -to <music end> -map 0:a -c copy "$tmp"
```

Copy the audio stream only. Ogg cannot hold the mjpeg picture stream (`Unsupported codec id`). Re-add tags and art with mutagen afterwards. Use −50 or −60 dB so a fade-out is not clipped. Confirm the new start and end are music with `volumedetect`, then replace the file. A result within a few seconds of the catalogue length is the same song.

## Plexamp questions that come up

- **"Low Quality" badge** on AAC or Opus: Plexamp labels every lossy file that way. A q1 AAC at 260 to 320 kbps is the intended encode. Do not re-encode.
- **Star count or number next to the format**: that is the bitrate in kbps for the whole file, cover art included.
- **Resamplers**: AirPods and the phone speaker run at 48 kHz. A 44.1 file is converted once on playback. When a 48 kHz file follows 44.1 tracks, Plexamp holds 44.1 for gapless fades, so it goes 48 → 44.1 → 48. Pausing and playing again lets Plexamp switch to 48. All of this happens on the phone, not the server.
- **Two Plex scans per merge** that retires albums: one after moving the old albums out (then empty the trash), one after merging the batch.

## macOS and SMB pitfalls

- Names on SMB are often NFD. Normalize to NFC before comparing or building paths.
- `[YYYY] Album` paths are glob classes. Always quote them in zsh. In Python, `Path.glob("[2010]*")` matches nothing. Use `iterdir()` and `startswith`.
- The share is case-insensitive. Check for an existing folder by folded name, never by `Path.exists()` on a guessed spelling.
- `/Volumes/Shared/Music/Enrique Iglesias/_QUXIZ~H` is a broken entry. Walk with an `onerror` handler and never `rglob` that artist.
- `shutil.move` across volumes copies and then deletes. Within the share it is a rename.
- There is no Python on the NAS, and the NAS ffmpeg (0.8) cannot read Opus. Probe from the Mac over SMB.
- Writing tags or files under `/Volumes/Shared` needs the full-permission shell.
