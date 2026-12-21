#!/usr/bin/python3
# usage: stage_release.py <source dir> <batch dir> <albumartist> "<sub/[YYYY] Folder>" <itunes collectionId> <country> [--source-cover] [--dry]
#   Moves one release's audio (FLAC, ALAC/AAC .m4a, MP3) into <batch>/<albumartist>/<sub/[YYYY] Folder>/[Disc N/]NN. Title.ext,
#   tagged from iTunes: album, year, titles (when number and length match within 4 s), totals, and 1200 px art as cover.jpg + embedded.
#   Tracks that don't match keep their own title; they are listed so you can check the order. Guests become "Main feat. X".
#   --source-cover keeps the source folder's own .jpg (when over 50 KB) instead of the iTunes art.
#   Non-audio leftovers go to <batch's parent>/ToDelete/<batch>-leftover-clutter/<source path>; the source folder is then removed.
import sys, os, re, glob, json, shutil, urllib.request
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4, MP4Cover
from mutagen.id3 import ID3, APIC, TIT2, TPE1, TPE2, TALB, TDRC, TRCK, TPOS

args = [a for a in sys.argv[1:] if not a.startswith("--")]
if len(args) != 6:
    sys.exit(open(__file__).read().split("\nimport")[0])
src, batch, aa, dst, cid, country = args
DRY, SRC_COVER = "--dry" in sys.argv, "--source-cover" in sys.argv
AUD = (".flac", ".m4a", ".mp3")

r = json.load(urllib.request.urlopen(f"https://itunes.apple.com/lookup?id={cid}&entity=song&country={country}"))["results"]
alb = r[0]
tracks = {(t["discNumber"], t["trackNumber"]): t for t in r[1:] if t.get("wrapperType") == "track"}
album = re.sub(r" - (EP|Single)$", "", alb["collectionName"])
year = alb["releaseDate"][:4]
cover = urllib.request.urlopen(alb["artworkUrl100"].replace("100x100bb", "1200x1200bb")).read()
if SRC_COVER:
    own = [open(p, "rb").read() for p in glob.glob(glob.escape(src) + "/*.jpg")]
    own = [c for c in own if len(c) > 50000]
    if own: cover = own[0]
assert cover[:3] == b"\xff\xd8\xff", "cover is not a JPEG"

def num(v):
    try: return int(str(v).split("/")[0])
    except ValueError: return 0

def filename(t):
    return re.sub(r'[<>|"]', "", re.sub(r"[?*:/]", "_", t)).rstrip("_")

def credit(title, artist):
    title = title.replace("[", "(").replace("]", ")")
    m = re.match(r"(.*?)\s+feat\. (.+)$", title)
    if m and "(" not in m.group(2): title = f"{m.group(1)} (feat. {m.group(2)})"
    if artist != aa and artist.startswith(aa + " & "):
        guest = artist[len(aa) + 3:]
        if "feat." not in title: title = f"{title} (feat. {guest})"
    m = re.search(r"\(feat\. ([^)]+)\)", title)
    return title, (f"{aa} feat. {m.group(1)}" if m else aa)

def write(f, ti, ar, tn, tt, dn, dt):
    ext = f.rsplit(".", 1)[1].lower()
    if ext == "flac":
        a = FLAC(f)
        a.update({"title": ti, "artist": ar, "albumartist": aa, "album": album, "date": year,
                  "tracknumber": str(tn), "tracktotal": str(tt), "discnumber": str(dn), "disctotal": str(dt)})
        for k in ("totaltracks", "totaldiscs"):
            if k in a: del a[k]
        a.clear_pictures(); p = Picture(); p.type = 3; p.mime = "image/jpeg"; p.data = cover; a.add_picture(p)
    elif ext == "m4a":
        a = MP4(f)
        a.update({"\xa9nam": ti, "\xa9ART": ar, "aART": aa, "\xa9alb": album, "\xa9day": year,
                  "trkn": [(tn, tt)], "disk": [(dn, dt)], "covr": [MP4Cover(cover, MP4Cover.FORMAT_JPEG)]})
    else:
        a = ID3(f); a.delall("APIC")
        for fr in (TIT2(encoding=3, text=ti), TPE1(encoding=3, text=ar), TPE2(encoding=3, text=aa), TALB(encoding=3, text=album),
                   TDRC(encoding=3, text=year), TRCK(encoding=3, text=f"{tn}/{tt}"), TPOS(encoding=3, text=f"{dn}/{dt}"),
                   APIC(encoding=3, mime="image/jpeg", type=3, data=cover)):
            a.add(fr)
    a.save()

files = sorted(p for p in glob.glob(glob.escape(src) + "/**/*", recursive=True) if p.lower().endswith(AUD))
info = []
for f in files:
    m = mutagen.File(f, easy=True); g = lambda k: (m.get(k) or ["0"])[0]
    dn = num(g("discnumber")) or (2 if re.search(r"/(CD|Disc ?)2/", f, re.I) else 1)
    info.append((dn, num(g("tracknumber")), f, m.info.length, (m.get("title") or [""])[0], (m.get("artist") or [aa])[0]))
if not info: sys.exit("no audio in " + src)
dt = max(i[0] for i in info)
out_dir = os.path.join(batch, aa, dst)
print(f"{aa}/{dst}: {len(info)} files -> {album} ({year}), {dt} disc(s), iTunes has {len(tracks)}")
for dn, tn, f, length, ti, ar in sorted(info):
    t = tracks.get((dn, tn))
    if t and abs(t["trackTimeMillis"] / 1000 - length) < 4: ti = t["trackName"]
    else: print(f"  unmatched {dn}-{tn} {ti} {length:.0f}s vs {t['trackTimeMillis'] / 1000:.0f}s" if t else f"  unmatched {dn}-{tn} {ti} (not on iTunes)")
    ti, ar = credit(ti, ar)
    tt = sum(1 for k in tracks if k[0] == dn) or sum(1 for i in info if i[0] == dn)
    sub = os.path.join(out_dir, f"Disc {dn}") if dt > 1 else out_dir
    out = os.path.join(sub, f"{tn:02d}. {filename(ti)}.{f.rsplit('.', 1)[1].lower()}")
    if DRY: continue
    os.makedirs(sub, exist_ok=True); shutil.move(f, out); write(out, ti, ar, tn, tt, dn, dt)
if DRY: sys.exit("dry run, nothing moved")
open(os.path.join(out_dir, "cover.jpg"), "wb").write(cover)
rest = [p for p in glob.glob(glob.escape(src) + "/**/*", recursive=True) if os.path.isfile(p) and not p.endswith(".DS_Store")]
if rest:
    root = os.path.dirname(os.path.abspath(batch))
    park = os.path.join(root, "ToDelete", os.path.basename(os.path.abspath(batch)) + "-leftover-clutter", os.path.relpath(src, os.path.join(root, "complete")))
    os.makedirs(park, exist_ok=True)
    for p in rest: shutil.move(p, os.path.join(park, os.path.basename(p)))
    print(f"  parked {len(rest)} leftover file(s)")
shutil.rmtree(src)
