#!/usr/bin/python3
# usage: fixtrailer.py <file.flac> ... -- drop junk after the last sample; keeps tags/art; replaces only when the audio MD5 matches the header
import sys, os, subprocess, tempfile
here = os.path.dirname(os.path.realpath(__file__))
venv = os.path.join(here, ".venv", "bin", "python")
try:
    from mutagen.flac import FLAC
except ImportError:
    os.execv(venv, [venv, os.path.abspath(__file__)] + sys.argv[1:])
for f in sys.argv[1:]:
    q = lambda *a: subprocess.run(["metaflac", *a, f], capture_output=True, text=True).stdout.strip()
    n, md5 = q("--show-total-samples"), q("--show-md5sum")
    d = tempfile.mkdtemp(dir=os.path.dirname(f))
    wav, new = os.path.join(d, "a.wav"), os.path.join(d, "a.flac")
    subprocess.run(["flac", "-s", "-d", "-F", "--until=" + n, "-o", wav, f], capture_output=True)
    subprocess.run(["flac", "-s", "-8", "-o", new, wav], capture_output=True)
    ok = False
    if os.path.exists(new):
        src, dst = FLAC(f), FLAC(new)
        if dst.tags is None:
            dst.add_tags()
        dst.tags.clear()
        if src.tags:
            dst.tags.extend(list(src.tags))
        for p in src.pictures:
            dst.add_picture(p)
        dst.save()
        ok = subprocess.run(["metaflac", "--show-md5sum", new], capture_output=True, text=True).stdout.strip() == md5 \
            and subprocess.run(["flac", "-t", "-s", new]).returncode == 0 \
            and len(FLAC(new).tags or []) == len(src.tags or [])
    if ok: os.replace(new, f)
    for x in os.listdir(d): os.remove(os.path.join(d, x))
    os.rmdir(d)
    print("FIXED" if ok else "FAILED", os.path.basename(f))
