# Soulseek Downloads

This folder is the Mac-side intake for Hélder's Plex music library. Any request about music here (a YouTube link, `complete/`, a `Ready N` batch, curating, converting, "merge into main") follows one skill:

1. Read `~/.cursor/skills/curating-music-for-plex/SKILL.md` before doing anything. It links `reference.md` for tagging code and lookups.
2. When `/Volumes/Shared` is mounted, read the house rules in `/Volumes/Shared/QBitTorrent/AGENTS.md`. Mount with `osascript -e 'mount volume "smb://hgo@NASHome._smb._tcp.local/Shared"'`.
3. The open batch number comes from `~/.cursor/skills/curating-music-for-plex/merged-batches.txt`: the last merged `N` plus one.

Never touch `downloading/`. Losers go to `ToDelete/`, never to the trash. Damaged files that need a new download go to `Redownload/`, keeping their path inside the batch.

Every reusable script lives in `tools/`, documented in `tools/README.md`. Put new reusable scripts there and add them to that README; one-off scripts stay in `/tmp`. `complete/` keeps links to `flac2aac.sh`, `yt-audio.sh`, `yt-audio.py` and `yt_album.py`, so they still run from there.
