#!/usr/bin/python3
# usage: redownload.py <batch dir> [--apply]
#   Run after flac2aac.sh. Any lossless file still in the batch (FLAC, ALAC, WAV, AIFF) is one the converter refused,
#   so its source is damaged. Prints each with what ffmpeg reports, and with --apply moves it to
#   Soulseek Downloads/Redownload/<same path inside the batch>, so the batch merges without it.
import sys, os, shutil, subprocess
sys.path.insert(0, "/Users/helder.goncalves/Library/Python/3.9/lib/python/site-packages")
import mutagen

REDOWNLOAD = "/Users/helder.goncalves/Soulseek Downloads/Redownload"
batch = sys.argv[1]; APPLY = "--apply" in sys.argv
if not os.path.isdir(batch): sys.exit(f"no such folder: {batch}")

def lossless(path):
    ext = path.lower().rsplit(".", 1)[-1]
    if ext in ("flac", "wav", "aiff", "aif", "ape", "wv"): return True
    if ext == "m4a":
        try: return mutagen.File(path).info.codec.startswith("alac")
        except Exception: return False
    return False

def problem(path):
    err = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "null", "-"], capture_output=True, text=True).stderr.strip()
    return err.splitlines()[0][:90] if err else "decodes cleanly; check the converter log"

found = []
for root, dirs, files in os.walk(batch):
    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
    found += [os.path.join(root, f) for f in sorted(files) if lossless(os.path.join(root, f))]
for p in found:
    rel = os.path.relpath(p, batch)
    print(f"{rel} | {problem(p)}")
    if APPLY:
        os.makedirs(os.path.join(REDOWNLOAD, os.path.dirname(rel)), exist_ok=True)
        shutil.move(p, os.path.join(REDOWNLOAD, rel))
print(f"{len(found)} damaged file(s)" + (" moved to Redownload/" if APPLY and found else ""))
