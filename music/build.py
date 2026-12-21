#!/usr/bin/python3
# usage: build.py <plan.json> [--apply]
#   plan.json: {"batch": "<dir>", "park": "<dir>", "releases": [{"src": rel, "artist": .., "album": .., "year": .., "sub": ""|"Singles"|"Other"|"Live", "ep": bool, "dz": id}],
#               "park_srcs": [rel, ...]}
# A release with "hold": true stays in place. Sources are relative to "root" (default: Soulseek's complete/).
import sys, os, re, json, shutil, unicodedata, urllib.request, collections
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3, APIC
from mutagen.mp4 import MP4, MP4Cover

plan = json.load(open(sys.argv[1])); APPLY = "--apply" in sys.argv
C = plan.get("root", "/Users/helder.goncalves/Soulseek Downloads/complete").rstrip("/") + "/"
B, P = plan["batch"].rstrip("/") + "/", plan["park"].rstrip("/") + "/"
AUD = (".flac", ".mp3", ".m4a", ".opus")
safe = lambda s: re.sub(r'[?*"<>|]', "", s).replace(":", " -").replace("/", "-").strip().rstrip(".")

def num(v):
    try: return int(str(v).split("/")[0])
    except Exception: return 0

def tags(path):
    m = mutagen.File(path, easy=True); g = lambda k: (m.get(k) or [""])[0]
    return m, g("title"), num(g("tracknumber")), num(g("discnumber")) or 1

def embedded(path):
    try:
        if path.endswith(".flac"): p = FLAC(path).pictures; return p[0].data if p else None
        if path.endswith(".mp3"): a = ID3(path).getall("APIC"); return a[0].data if a else None
        if path.endswith(".m4a"): c = MP4(path).get("covr"); return bytes(c[0]) if c else None
    except Exception: return None

def set_art(path, img):
    if path.endswith(".flac"):
        a = FLAC(path); a.clear_pictures(); p = Picture(); p.type = 3; p.mime = "image/jpeg"; p.data = img; a.add_picture(p); a.save()
    elif path.endswith(".mp3"):
        t = ID3(path); t.delall("APIC"); t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=img)); t.save()
    elif path.endswith(".m4a"):
        a = MP4(path); a["covr"] = [MP4Cover(img, MP4Cover.FORMAT_JPEG)]; a.save()

stats = collections.Counter()
for r in plan["releases"]:
    src = C + r["src"]
    if r.get("hold"): stats["held"] += 1; continue
    files = []
    for root, _, fs in os.walk(src):
        files += [os.path.join(root, f) for f in fs if f.lower().endswith(AUD)]
    rows = []
    for f in files:
        m, title, tn, dn = tags(f)
        rows.append((dn, tn, title or os.path.splitext(os.path.basename(f))[0], f))
    rows.sort()
    discs = sorted(set(x[0] for x in rows))
    name = "[%s] %s%s" % (r["year"], safe(r["album"]), " (EP)" if r.get("ep") else "")
    dest = B + safe(r["artist"]) + "/" + (r["sub"] + "/" if r.get("sub") else "") + name
    print("%-6s %3d %s%s" % (r.get("sub") or ("ep" if r.get("ep") else "album"), len(rows), dest[len(B):], "  discs:%d" % len(discs) if len(discs) > 1 else ""))
    stats["releases"] += 1; stats["tracks"] += len(rows)
    if not APPLY: continue
    img = None
    for root, _, fs in os.walk(src):
        for f in sorted(fs, key=lambda x: (not re.match(r"(cover|folder|front)", x, re.I), x)):
            if f.lower().endswith((".jpg", ".jpeg", ".png")) and re.match(r"(cover|folder|front)", f, re.I) and img is None:
                img = open(os.path.join(root, f), "rb").read()
    img = img or next((e for e in (embedded(x[3]) for x in rows) if e), None)
    if img is None and r.get("dz"):
        img = urllib.request.urlopen(json.load(urllib.request.urlopen("https://api.deezer.com/album/%s" % r["dz"]))["cover_xl"]).read()
    for i, (dn, tn, title, f) in enumerate(rows, 1):
        d = dest + ("/Disc %d" % dn if len(discs) > 1 else "")
        os.makedirs(d, exist_ok=True)
        out = "%s/%02d. %s%s" % (d, tn or i, safe(title)[:150], os.path.splitext(f)[1].lower())
        shutil.move(f, out)
        m = mutagen.File(out, easy=True)
        m["album"] = r["album"]; m["albumartist"] = r["artist"]; m["date"] = str(r["year"])
        if not m.get("title"): m["title"] = title
        m.save()
        if img and not embedded(out): set_art(out, img)
    if img: open(dest + "/cover.jpg", "wb").write(img)
    else: print("   !! no cover")
for s in plan.get("park_srcs", []):
    print("PARK", s); stats["parked"] += 1
    if APPLY and os.path.exists(C + s):
        os.makedirs(os.path.dirname(P + s), exist_ok=True); shutil.move(C + s, P + s)
print(dict(stats))
