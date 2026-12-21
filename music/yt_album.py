#!/usr/bin/python3
# usage: yt_album.py <itunes collectionId> <country> <batch dir> [n=videoId ...] [--dry]
import sys, os, re, json, glob, base64, subprocess, unicodedata, urllib.request, urllib.parse
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
from mutagen.oggopus import OggOpus
from mutagen.mp4 import MP4, MP4Cover
from mutagen.flac import Picture

cid, country, batch = sys.argv[1:4]
over = dict(a.split("=", 1) for a in sys.argv[4:] if "=" in a)
DRY = "--dry" in sys.argv
fold = lambda s: re.sub(r"[^a-z0-9]", "", "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).casefold())
safe = lambda s: re.sub(r'[?*"<>|]', "", s).replace(":", " -").replace("/", "-").strip().rstrip(".")

if cid.startswith("dz:"):
    dz = json.load(urllib.request.urlopen("https://api.deezer.com/album/" + cid[3:]))
    tr = dz["tracks"]["data"]
    res = [dict(artistName=dz["artist"]["name"], collectionName=dz["title"], releaseDate=dz["release_date"], artworkUrl100=dz["cover_xl"])]
    res += [dict(wrapperType="track", discNumber=1, discCount=1, trackNumber=i, trackCount=len(tr), trackName=t["title"],
                 trackTimeMillis=t["duration"] * 1000, artistName=t["artist"]["name"]) for i, t in enumerate(tr, 1)]
else:
    res = json.load(urllib.request.urlopen("https://itunes.apple.com/lookup?id=%s&entity=song&country=%s" % (cid, country)))["results"]
alb = res[0]; songs = sorted([r for r in res if r.get("wrapperType") == "track"], key=lambda r: (r["discNumber"], r["trackNumber"]))
artist, album, year = alb["artistName"], alb["collectionName"], alb["releaseDate"][:4]
album = re.sub(r" - (EP|Single)$", "", album)
total = len(songs); discs = max(s["discCount"] for s in songs)
out = "%s/%s/[%s] %s" % (batch, safe(artist), year, safe(album))
art = urllib.request.urlopen(alb["artworkUrl100"].replace("100x100bb", "1000x1000bb")).read()
print("== %s / [%s] %s: %d tracks -> %s" % (artist, year, album, total, out))

def search(title, secs):
    q = "%s %s" % (artist, re.sub(r"\s*[\(\[]feat[^\)\]]*[\)\]]", "", title, flags=re.I))
    lines = []
    for query in ("ytsearch6:%s - Topic %s" % (artist, q[len(artist) + 1:]), "ytsearch10:" + q):
        lines += subprocess.run(["yt-dlp", "--flat-playlist", "--print", "%(id)s\t%(channel)s\t%(duration)s\t%(title)s", query],
                                capture_output=True, text=True).stdout.splitlines()
    best = None
    for ln in lines:
        vid, ch, dur, vt = ln.split("\t", 3)
        if dur in ("NA", "None"): continue
        diff = abs(float(dur) - secs)
        if diff > 8 or fold(title.split("(")[0])[:12] not in fold(vt): continue
        if re.search(r"live|ao vivo|remix|cover|karaoke|instrumental|8d|sped|slowed", vt, re.I) and not re.search(r"live|remix", title, re.I): continue
        rank = (0 if fold(ch) == fold(artist + "topic") else 1 if fold(artist) in fold(ch) else 2, diff)
        if best is None or rank < best[0]: best = (rank, vid, ch, float(dur), vt)
    return best

if not DRY: os.makedirs(out, exist_ok=True)
for s in songs:
    n, title, secs = s["trackNumber"], s["trackName"], s["trackTimeMillis"] / 1000
    d = "%s/Disc %d" % (out, s["discNumber"]) if discs > 1 else out
    if str(n) in over: pick = (None, over[str(n)], "override", secs, "")
    else: pick = search(title, secs)
    if not pick: print("!! %02d. %s  no YouTube match" % (n, title)); continue
    flags = ("  ?? not the artist's channel, check or override" if pick[0] and pick[0][0] == 2 else "") + \
            ("  ~~ %+.1fs, trim after download" % (pick[3] - secs) if abs(pick[3] - secs) > 1.5 else "")
    print("%02d. %-45s %s | %s | %.0fs vs %.0fs%s" % (n, title, pick[1], pick[2], pick[3], secs, flags))
    if DRY: continue
    os.makedirs(d, exist_ok=True); base = "%s/%02d. %s" % (d, n, safe(title))
    subprocess.run(["yt-dlp", "-q", "-f", "bestaudio[acodec=opus]/bestaudio", "-x", "-o", base + ".%(ext)s", "https://www.youtube.com/watch?v=" + pick[1]], check=True)
    stem = unicodedata.normalize("NFC", os.path.basename(base))
    f = [os.path.join(d, x) for x in os.listdir(d) if x.endswith((".opus", ".m4a")) and unicodedata.normalize("NFC", os.path.splitext(x)[0]) == stem][0]
    feat = re.search(r"[\(\[]feat\.? ([^\)\]]+)[\)\]]", title, re.I)
    track_artist = "%s feat. %s" % (s["artistName"], feat.group(1)) if feat and "feat" not in s["artistName"].lower() else s["artistName"]
    tags = dict(title=title, artist=track_artist, albumartist=artist, album=album, date=year)
    if f.endswith(".opus"):
        a = OggOpus(f); a.delete(); a = OggOpus(f); a.update(tags)
        a["tracknumber"] = "%d/%d" % (n, s["trackCount"])
        if discs > 1: a["discnumber"] = "%d/%d" % (s["discNumber"], discs)
        p = Picture(); p.type = 3; p.mime = "image/jpeg"; p.data = art
        a["metadata_block_picture"] = base64.b64encode(p.write()).decode()
    else:
        a = MP4(f); a.delete(); a = MP4(f)
        for k, v in dict(title="\xa9nam", artist="\xa9ART", albumartist="aART", album="\xa9alb", date="\xa9day").items(): a[v] = tags[k]
        a["trkn"] = [(n, s["trackCount"])]
        if discs > 1: a["disk"] = [(s["discNumber"], discs)]
        a["covr"] = [MP4Cover(art, MP4Cover.FORMAT_JPEG)]
    a.save()
if not DRY: open(out + "/cover.jpg", "wb").write(art)
