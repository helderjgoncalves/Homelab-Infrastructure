#!/usr/bin/python3
# usage: plexq.py [-X PUT|POST] <path> [<path> ...]  -- Plex requests (GET unless -X); the token is read from maintainerr.sqlite and never printed
import sys, subprocess, tempfile, sqlite3, os, json
DB = "/srv/stacks/media-automation/appdata/maintainerr/maintainerr.sqlite"
args = sys.argv[1:]
method = "GET"
if args[:1] == ["-X"]:
    method, args = args[1].upper(), args[2:]
    assert method in ("PUT", "POST"), method
with tempfile.NamedTemporaryFile(suffix=".sqlite") as f:
    f.write(subprocess.run(["ssh", "nas", "cat '%s'" % DB], capture_output=True).stdout); f.flush()
    tok = sqlite3.connect(f.name).execute("select plex_auth_token from settings").fetchone()[0]
for p in args:
    cmd = 'read T; curl -sk -m 120 -X %s -w "\\nHTTP %%{http_code}" -H "X-Plex-Token: $T" -H "Accept: application/json" "https://127.0.0.1:32400%s"' % (method, p) if method != "GET" else \
          'read T; curl -sk -m 120 -H "X-Plex-Token: $T" -H "Accept: application/json" "https://127.0.0.1:32400%s"' % p
    sys.stdout.write(subprocess.run(["ssh", "nas", cmd], input=tok + "\n", capture_output=True, text=True).stdout + "\n")
