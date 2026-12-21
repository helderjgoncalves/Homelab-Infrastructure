# yt-audio.sh

Saves the best audio-only stream from a YouTube link, or any other URL yt-dlp supports. Opus is copied to `.opus`. AAC stays `.m4a`. The audio is never re-encoded, so the file is exactly what YouTube serves, usually Opus at about 130 to 150 kbps, 48 kHz.

## Requirements

- `yt-dlp` and `ffmpeg` on `PATH` (`brew install yt-dlp ffmpeg`)
- Python 3. The first run creates `.venv` next to the script and installs `mutagen` into it. `yt-audio.py` must sit in the same folder as `yt-audio.sh`.

## Usage

```bash
./yt-audio.sh "https://www.youtube.com/watch?v=..."
./yt-audio.sh -o ~/Music "https://youtu.be/..." "https://www.youtube.com/watch?v=..."
```

Files land in the current directory. `-o DIR` chooses another folder, created if missing. Several URLs run one after another.

Each finished file prints one line: `opus` or `aac`, then `Artist — Title`, then the path.

## What it writes

| Field | Source |
|---|---|
| Filename | The video title, with `\ / : * ? " < > |` replaced by `-` |
| Artist | YouTube's `artist` or `creator`, else the part before ` - ` in the title. Several artists are joined with `, ` |
| Album artist | YouTube's `album_artist`, else the first artist |
| Title | YouTube's `track`, else the part after ` - ` in the title |
| Album | YouTube's `album`, else the title |
| Date | `release_date`, else the upload date |
| Cover | The video thumbnail, converted to JPEG and embedded |

Temporary files (`<id>.webm`, `<id>.jpg`, `<id>.webp`) are removed after tagging.

## What still needs curating

A download is a raw YouTube rip, not a library-ready track. Before it goes into a `Ready` batch:

- **Title and filename** usually still carry `(Official Video)` or `(Video Oficial)`. Rename to `NN. Title.ext`.
- **Artists** joined with `, ` need to become `Primary feat. Guest`, with the album artist set to the library folder name.
- **Date** falls back to the upload date, which can be years after the real release. Check it against the catalogue.
- **Cover** is the video frame, usually 1280×720. Replace it with the square catalogue art.
- **Silence** before and after the music in videos is not trimmed.
- **Quality** is lossy. If the library already has the song in a better format, the rip is a duplicate.
