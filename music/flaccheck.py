#!/usr/bin/python3
# usage: flaccheck.py <dir> -- per FLAC: OK, TRAILER (all samples decode, junk after), TRUNC (fewer samples than header), BROKEN
import sys, os, re, subprocess
from concurrent.futures import ThreadPoolExecutor
fs = [os.path.join(r, f) for r, _, n in os.walk(sys.argv[1]) for f in n if f.endswith(".flac")]
def check(f):
    p = subprocess.run(["flac", "-t", "-s", f], capture_output=True, text=True)
    if p.returncode == 0: return "OK", f, ""
    total = subprocess.run(["metaflac", "--show-total-samples", f], capture_output=True, text=True).stdout.strip()
    m = re.findall(r"after processing (\d+) samples", p.stderr)
    if not total.isdigit() or not m: return "BROKEN", f, p.stderr.strip().splitlines()[-1][:80] if p.stderr.strip() else ""
    got, tot = int(m[0]), int(total)
    return ("TRAILER" if got >= tot else "TRUNC"), f, "%.1f%%" % (100 * got / tot if tot else 0)
with ThreadPoolExecutor(8) as ex:
    for st, f, note in sorted(ex.map(check, fs)):
        print(st, note, os.path.relpath(f, sys.argv[1]))
