#!/usr/bin/python3
# usage: inv.py [root]  -- one line per folder with audio: count, formats, bitrate, artist | album | year
import sys, os, collections
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
import mutagen

C = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
AUD = (".flac", ".mp3", ".m4a", ".opus", ".ogg", ".wav", ".aiff", ".aif", ".ape", ".wv")
for root, dirs, files in sorted(os.walk(C)):
    dirs.sort()
    au = [f for f in files if f.lower().endswith(AUD)]
    if not au: continue
    fmt = collections.Counter(os.path.splitext(f)[1][1:].lower() for f in au)
    tags = collections.Counter(); rates = []
    for f in au[:6]:
        try:
            m = mutagen.File(os.path.join(root, f), easy=True)
            if m is None: continue
            g = lambda k: (m.get(k) or ["?"])[0]
            tags[(g("albumartist") if g("albumartist") != "?" else g("artist"), g("album"), g("date")[:4])] += 1
            br = getattr(m.info, "bitrate", 0) or 0
            sr, bits = getattr(m.info, "sample_rate", 0), getattr(m.info, "bits_per_sample", 0)
            rates.append("%d/%d" % (bits, sr // 1000) if bits else "%dk" % (br // 1000))
        except Exception:
            pass
    t = tags.most_common(1)[0][0] if tags else ("?", "?", "?")
    q = collections.Counter(rates).most_common(1)[0][0] if rates else "?"
    print("%3d %-10s %-7s %s | %s | %s   <%s>" % (len(au), ",".join("%s%d" % (k, v) for k, v in fmt.items()), q, t[0], t[1], t[2], os.path.relpath(root, C)))
