#!/usr/bin/env python3
"""Merge a curated Ready batch into the Plex music library.

Usage:
    merge_batch.py "<Ready N>" [--music /Volumes/Shared/Music] [--apply]

Without --apply it prints the plan and changes nothing.

Only the library's top-level names and the folders of the batch's own artists
are read. The library is never walked as a whole.
"""
import argparse
import os
import re
import shutil
import sys
import unicodedata
from datetime import date
from pathlib import Path

AUDIO = {".mp3", ".m4a", ".flac", ".opus", ".ogg", ".wav", ".aac", ".wma"}
SUBS = {"other", "live", "singles", "bootlegs"}
COMPANIONS = {".lrc", ".txt"}
LEDGER = Path.home() / ".cursor/skills/curating-music-for-plex/merged-batches.txt"


def nfc(s):
    return unicodedata.normalize("NFC", s)


def fold(s):
    s = unicodedata.normalize("NFD", nfc(s))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "", s.casefold())


def visible_dirs(folder):
    return [p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")]


def audio_under(folder):
    out = []
    for dirpath, dirnames, filenames in os.walk(folder, onerror=lambda e: None):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if Path(fn).suffix.lower() in AUDIO and not fn.startswith("."):
                out.append(Path(dirpath) / fn)
    return out


def find_child(folder, name):
    if folder is None or not folder.is_dir():
        return None
    want = fold(name)
    hits = [p for p in visible_dirs(folder) if fold(p.name) == want]
    if len(hits) > 1:
        raise SystemExit(f"ambiguous: {folder} has {[p.name for p in hits]} for {name!r}")
    return hits[0] if hits else None


class Plan:
    def __init__(self):
        self.moves = []      # (src, dest, audio_count)
        self.adds = []       # (src_album, dest_album, [files])
        self.conflicts = []
        self.notes = []


def plan_album(plan, album, dest_parent, label):
    """Album goes into dest_parent: move it whole, or add tracks to the existing one."""
    incoming = audio_under(album)
    if not incoming:
        plan.notes.append(f"skip, no audio: {album}")
        return
    clash = find_child(dest_parent, album.name)
    if clash is None:
        plan.moves.append((album, dest_parent / nfc(album.name), len(incoming)))
        return
    existing = {nfc(p.relative_to(clash).as_posix()).casefold() for p in audio_under(clash)}
    collide = [p for p in incoming if nfc(p.relative_to(album).as_posix()).casefold() in existing]
    if collide:
        for p in collide:
            plan.conflicts.append(f"{label}: {clash / p.relative_to(album)} already exists")
        return
    plan.adds.append((album, clash, incoming))


def build_plan(ready, music):
    plan = Plan()
    lib = {}
    for name in os.listdir(music):
        if not name.startswith("."):
            lib.setdefault(fold(name), []).append(nfc(name))

    for artist in sorted(visible_dirs(ready), key=lambda p: nfc(p.name).casefold()):
        hits = lib.get(fold(artist.name), [])
        if len(hits) > 1:
            plan.conflicts.append(f"{artist.name}: matches several library folders {hits}")
            continue
        loose = [p for p in artist.iterdir() if p.is_file() and p.suffix.lower() in AUDIO]
        if loose:
            plan.conflicts.append(f"{artist.name}: audio directly in the artist folder")
            continue
        if not hits:
            n = len(audio_under(artist))
            plan.moves.append((artist, music / nfc(artist.name), n))
            continue

        dest_artist = music / hits[0]
        if nfc(artist.name) != hits[0]:
            plan.notes.append(f"{artist.name}: library spelling is {hits[0]!r}, check albumartist tags")
        for child in sorted(visible_dirs(artist), key=lambda p: nfc(p.name).casefold()):
            if fold(child.name) in SUBS:
                if any(p.is_file() and p.suffix.lower() in AUDIO for p in child.iterdir()):
                    plan.conflicts.append(f"{artist.name}/{child.name}: audio directly in the subcategory")
                    continue
                dest_sub = find_child(dest_artist, child.name)
                if dest_sub is None:
                    plan.moves.append((child, dest_artist / nfc(child.name), len(audio_under(child))))
                    continue
                for album in sorted(visible_dirs(child), key=lambda p: nfc(p.name).casefold()):
                    plan_album(plan, album, dest_sub, f"{hits[0]}/{dest_sub.name}")
            else:
                plan_album(plan, child, dest_artist, hits[0])
    return plan


def print_plan(plan, ready, music):
    for src, dest, n in plan.moves:
        print(f"MOVE {n:4}  {src.relative_to(ready)}  ->  {dest.relative_to(music)}")
    for src, dest, files in plan.adds:
        print(f"ADD  {len(files):4}  {src.relative_to(ready)}  ->  {dest.relative_to(music)}")
        for f in files:
            print(f"            + {f.relative_to(src)}")
    for note in plan.notes:
        print(f"NOTE  {note}")
    for c in plan.conflicts:
        print(f"CONFLICT  {c}")
    total = sum(n for _, _, n in plan.moves) + sum(len(f) for _, _, f in plan.adds)
    print(f"\nplan: {len(plan.moves)} moves, {len(plan.adds)} adds, {total} audio files, "
          f"{len(plan.conflicts)} conflicts")
    return total


def apply_plan(plan, ready, music):
    moved = []
    for src, dest, n in plan.moves:
        if dest.exists() or find_child(dest.parent, dest.name) is not None:
            raise SystemExit(f"refusing to replace {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        moved.append((dest, n))
        print(f"moved {dest.relative_to(music)}")

    added = []
    for src_album, dest_album, files in plan.adds:
        for f in files:
            rel = f.relative_to(src_album)
            target = dest_album / Path(*[nfc(part) for part in rel.parts])
            if target.exists():
                raise SystemExit(f"refusing to replace {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(target))
            added.append(target)
            print(f"added {target.relative_to(music)}")
            for extra in f.parent.iterdir():
                if extra.stem == f.stem and extra.suffix.lower() in COMPANIONS:
                    extra_target = target.with_suffix(extra.suffix)
                    if not extra_target.exists():
                        shutil.move(str(extra), str(extra_target))
        cover = src_album / "cover.jpg"
        if cover.exists() and not (dest_album / "cover.jpg").exists():
            shutil.move(str(cover), str(dest_album / "cover.jpg"))
            print(f"cover {dest_album.relative_to(music)}")

    problems = []
    for dest, n in moved:
        got = len(audio_under(dest))
        if got != n:
            problems.append(f"{dest}: expected {n} audio, found {got}")
    for p in added:
        if not p.is_file():
            problems.append(f"missing {p}")
    if problems:
        print("\nVERIFY FAILED")
        for p in problems:
            print(f"  {p}")
        sys.exit(1)

    remaining = audio_under(ready)
    if remaining:
        print(f"\n{len(remaining)} audio files still in {ready}, folder kept:")
        for p in remaining:
            print(f"  {p}")
        sys.exit(2)

    leftovers = []
    for dirpath, dirnames, filenames in os.walk(ready, topdown=False):
        for fn in filenames:
            p = Path(dirpath) / fn
            if fn == ".DS_Store":
                p.unlink()
            else:
                leftovers.append(p)
        try:
            Path(dirpath).rmdir()
        except OSError:
            pass
    if leftovers:
        print(f"\n{ready} kept, non-audio leftovers (not deleted):")
        for p in leftovers:
            print(f"  {p}")
    else:
        print(f"\nremoved empty {ready}")
    total = sum(n for _, n in moved) + len(added)
    print(f"verified {total} audio files in the library")
    artists = sorted({p.relative_to(music).parts[0] for p in [d for d, _ in moved] + added}, key=str.casefold)
    with open(LEDGER, "a", encoding="utf-8") as log:
        log.write(f"{nfc(ready.name)}\t{date.today().isoformat()}\t{total} audio\t{', '.join(map(nfc, artists))}\n")
    print(f"logged {ready.name} in {LEDGER}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ready", type=Path)
    ap.add_argument("--music", type=Path, default=Path("/Volumes/Shared/Music"))
    ap.add_argument("--apply", action="store_true", help="perform the moves")
    args = ap.parse_args()

    if not args.ready.is_dir():
        raise SystemExit(f"not a folder: {args.ready}")
    if not args.music.is_dir():
        raise SystemExit(f"library not found (is the share mounted?): {args.music}")

    plan = build_plan(args.ready, args.music)
    total = print_plan(plan, args.ready, args.music)
    if plan.conflicts:
        raise SystemExit("conflicts found, nothing moved")
    if total == 0:
        raise SystemExit("nothing to merge")
    if not args.apply:
        print("dry run, rerun with --apply to move")
        return
    apply_plan(plan, args.ready, args.music)


if __name__ == "__main__":
    main()
