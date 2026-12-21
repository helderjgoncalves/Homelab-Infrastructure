import os, sys, shutil, unicodedata

src, dst = sys.argv[1], sys.argv[2]
nfc = lambda s: unicodedata.normalize("NFC", s)
copied = skipped = 0
temps = []


def resolve(parent, name):
    want = nfc(name)
    for x in os.listdir(parent):
        if nfc(x) == want:
            return os.path.join(parent, x)
    return None


def walk(s, d):
    global copied, skipped
    for name in sorted(os.listdir(s)):
        if name == ".DS_Store":
            continue
        sp = os.path.join(s, name)
        dp = resolve(d, name) or os.path.join(d, name)
        if os.path.isdir(sp):
            os.makedirs(dp, exist_ok=True)
            walk(sp, dp)
        elif os.path.exists(dp) and os.path.getsize(dp) == os.path.getsize(sp):
            skipped += 1
        else:
            shutil.copy2(sp, dp)
            copied += 1
    for x in os.listdir(d):
        if x.startswith(".") and x != ".DS_Store" and not os.path.exists(os.path.join(s, x)):
            temps.append(os.path.join(d, x))


os.makedirs(dst, exist_ok=True)
walk(src, dst)
print(f"copied {copied}, already there {skipped}")
for t in temps:
    print("stray", t)
