#!/usr/bin/python3
# usage: yt_sourced.py <batch dir> [--append]
#   Lists a batch's YouTube-sourced tracks (any .opus, or a file with a purl tag or a YouTube comment), one line per release,
#   in the format of /Volumes/Shared/QBitTorrent/youtube-sourced-to-upgrade.txt. Run it on the share copy just before the merge.
#   --append adds the lines that aren't already in that file.
import sys, os, unicodedata, collections
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
import mutagen

LIST = "/Volumes/Shared/QBitTorrent/youtube-sourced-to-upgrade.txt"
batch = sys.argv[1]
if not os.path.isdir(batch): sys.exit(f"no such folder: {batch}")
nfc = lambda s: unicodedata.normalize("NFC", s)

def youtube(path):
    if path.endswith(".opus"): return True
    try: tags = mutagen.File(path).tags or {}
    except Exception: return False
    return any("purl" in str(k).lower() or "youtube" in str(v).lower() for k, v in tags.items()
               if any(x in str(k).lower() for x in ("purl", "comment", "cmt")))

releases = collections.defaultdict(list)
for root, dirs, files in os.walk(batch):
    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
    for f in sorted(files):
        if f.lower().endswith((".opus", ".m4a", ".mp3")) and youtube(os.path.join(root, f)):
            rel = nfc(os.path.relpath(root, batch))
            rel = rel.rsplit("/Disc ", 1)[0] if "/Disc " in rel else rel
            releases[rel].append(os.path.splitext(nfc(f))[0])

lines = []
for rel, tracks in sorted(releases.items()):
    artist, release = rel.split("/", 1)
    folder = os.path.join(batch, rel)
    total = sum(1 for r, d, fs in os.walk(folder) for f in fs if f.lower().endswith((".opus", ".m4a", ".mp3", ".flac")))
    if len(tracks) == total:
        what = f"{release}, all {total} tracks" if total > 1 else f"{release}/{tracks[0].split('. ', 1)[-1]}"
    else:
        what = f"{release}/" + ", ".join(tracks)
    lines.append(f"{artist} - {what} (YouTube, Opus)")
print("\n".join(lines) or "no YouTube-sourced tracks")
if "--append" in sys.argv and lines:
    have = set(open(LIST, encoding="utf-8").read().splitlines())
    new = [l for l in lines if l not in have]
    with open(LIST, "a", encoding="utf-8") as fh: fh.write("".join(l + "\n" for l in new))
    print(f"appended {len(new)} line(s) to {LIST}")
