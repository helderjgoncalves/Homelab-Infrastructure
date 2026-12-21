#!/usr/bin/python3
# usage: fixcovers.py <batch dir>  -- release folders without cover.jpg get art from Deezer search, then iTunes
import sys, os, re, json, glob, urllib.request, urllib.parse
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3, APIC
from mutagen.mp4 import MP4, MP4Cover

def has_art(f):
    try:
        if f.endswith(".flac"): return bool(FLAC(f).pictures)
        if f.endswith(".mp3"): return bool(ID3(f).getall("APIC"))
        if f.endswith(".m4a"): return bool(MP4(f).get("covr"))
    except Exception: return False

def set_art(f, img):
    if f.endswith(".flac"):
        a = FLAC(f); p = Picture(); p.type = 3; p.mime = "image/jpeg"; p.data = img; a.add_picture(p); a.save()
    elif f.endswith(".mp3"):
        t = ID3(f); t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=img)); t.save()
    elif f.endswith(".m4a"):
        a = MP4(f); a["covr"] = [MP4Cover(img, MP4Cover.FORMAT_JPEG)]; a.save()

os.chdir(sys.argv[1])
rels = sorted(set(re.sub(r"/Disc \d+$", "", os.path.dirname(f)) for f in glob.glob("**/*.*", recursive=True) if f.endswith((".flac", ".mp3", ".m4a"))))
for rel in rels:
    if os.path.exists(rel + "/cover.jpg"): continue
    artist = rel.split("/")[0]; alb = re.sub(r"^\[\d{4}\] | \(EP\)$", "", rel.split("/")[-1])
    img = how = None
    try:
        r = json.load(urllib.request.urlopen("https://api.deezer.com/search/album?q=" + urllib.parse.quote(artist + " " + alb), timeout=20))["data"]
        if r: img = urllib.request.urlopen(r[0]["cover_xl"]).read(); how = "deezer: " + r[0]["artist"]["name"] + " - " + r[0]["title"]
    except Exception: pass
    if not img:
        try:
            r = json.load(urllib.request.urlopen("https://itunes.apple.com/search?" + urllib.parse.urlencode({"term": artist + " " + alb, "entity": "album", "limit": 5}), timeout=20))["results"]
            if r: img = urllib.request.urlopen(r[0]["artworkUrl100"].replace("100x100bb", "1000x1000bb")).read(); how = "itunes: " + r[0]["artistName"] + " - " + r[0]["collectionName"]
        except Exception: pass
    if not img: print("NO ART", rel); continue
    open(rel + "/cover.jpg", "wb").write(img)
    for f in glob.glob(glob.escape(rel) + "/**/*.*", recursive=True):
        if f.endswith((".flac", ".mp3", ".m4a")) and not has_art(f): set_art(f, img)
    print("art", rel, "<-", how)
