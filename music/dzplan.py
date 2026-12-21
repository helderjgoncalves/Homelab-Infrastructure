#!/usr/bin/python3
# usage: dzplan.py <inv.txt> <out.json>  -- draft a build.py plan by matching each inventoried folder on Deezer
import sys, re, json, unicodedata, urllib.request, urllib.parse
fold = lambda s: re.sub(r"[^a-z0-9]", "", "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).casefold())
LIVE = re.compile(r"ao vivo|\blive\b|en vivo", re.I)
out = []
for line in open(sys.argv[1]):
    m = re.match(r"\s*(\d+) \S+\s+\S+\s+(.*?) \| (.*?) \| (\S*)\s+<(.*)>$", line.rstrip())
    if not m: continue
    n, artist, album, year, src = int(m[1]), m[2], m[3], m[4], m[5]
    q = urllib.parse.quote('artist:"%s" album:"%s"' % (artist, re.sub(r"\s*[\(\[].*", "", album)))
    best = None
    try:
        for a in json.load(urllib.request.urlopen("https://api.deezer.com/search/album?q=" + q, timeout=20)).get("data", [])[:15]:
            if fold(a["artist"]["name"])[:6] != fold(artist)[:6]: continue
            score = (fold(a["title"]) != fold(album), abs(a["nb_tracks"] - n))
            if best is None or score < best[0]: best = (score, a)
    except Exception as e:
        print("!! lookup failed", src, e)
    r = dict(src=src, artist=artist, album=album, year=year, n=n, sub="", ep=False)
    if best:
        a = best[1]; d = json.load(urllib.request.urlopen("https://api.deezer.com/album/%d" % a["id"], timeout=20))
        r.update(dz=a["id"], dz_title=a["title"], dz_n=a["nb_tracks"], dz_type=a["record_type"], year=d.get("release_date", year)[:4] or year)
        t = a["record_type"]
        if t == "single" or n <= 3 and t != "compile": r["sub"] = "Singles"
        elif t == "compile": r["sub"] = "Other"
        elif t == "ep": r["ep"] = True
        if r["sub"] == "" and LIVE.search(album): r["sub"] = "Live"
        if n < a["nb_tracks"]: r["hold"] = True
    else:
        r["hold"] = True; r["dz_type"] = "?"
    out.append(r)
    print("%-5s %-7s %3d/%-3s %s | %s | %s%s  <%s>" % ("HOLD" if r.get("hold") else "ok", r.get("dz_type"), n, r.get("dz_n", "?"), artist, album, r["year"],
          (" -> " + r["sub"]) if r["sub"] else (" (EP)" if r["ep"] else ""), src))
json.dump(dict(batch="", park="", releases=out, park_srcs=[]), open(sys.argv[2], "w"), ensure_ascii=False, indent=1)
