#!/usr/bin/python3
# usage: plexbulk.py < paths.txt > out.jsonl  -- one GET per input line in a single ssh session; each output line is {"path": ..., "body": ...}; the token is read from maintainerr.sqlite and never printed
import sys, subprocess, tempfile, sqlite3, json
DB = "/srv/stacks/media-automation/appdata/maintainerr/maintainerr.sqlite"
paths = [l.strip() for l in sys.stdin if l.strip()]
with tempfile.NamedTemporaryFile(suffix=".sqlite") as f:
    f.write(subprocess.run(["ssh", "nas", "cat '%s'" % DB], capture_output=True).stdout); f.flush()
    tok = sqlite3.connect(f.name).execute("select plex_auth_token from settings").fetchone()[0]
remote = 'read T; while read -r P; do echo "@@PATH $P"; curl -sk -m 120 -H "X-Plex-Token: $T" -H "Accept: application/json" "https://127.0.0.1:32400$P"; echo; done'
out = subprocess.run(["ssh", "nas", remote], input=tok + "\n" + "\n".join(paths) + "\n", capture_output=True, text=True).stdout
for chunk in out.split("@@PATH ")[1:]:
    p, _, body = chunk.partition("\n")
    sys.stdout.write(json.dumps({"path": p, "body": body.strip()}) + "\n")
