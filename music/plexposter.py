#!/usr/bin/python3
# usage: plexposter.py < lines  -- each line "<ratingKey>\t<dir>\t<dir>..." (NAS paths); uploads the largest cover.jpg among the dirs as that item's poster, in one ssh session; the token is read from maintainerr.sqlite and never printed
import sys, subprocess, tempfile, sqlite3
DB = "/srv/stacks/media-automation/appdata/maintainerr/maintainerr.sqlite"
lines = [l.rstrip("\n") for l in sys.stdin if l.strip()]
with tempfile.NamedTemporaryFile(suffix=".sqlite") as f:
    f.write(subprocess.run(["ssh", "nas", "cat '%s'" % DB], capture_output=True).stdout); f.flush()
    tok = sqlite3.connect(f.name).execute("select plex_auth_token from settings").fetchone()[0]
remote = r'''read T
TAB=$(printf '\t')
while IFS= read -r L; do
  RK=${L%%"$TAB"*}; REST=${L#*"$TAB"}; BEST=; BS=0
  OLDIFS=$IFS; IFS=$TAB
  for D in $REST; do F="$D/cover.jpg"; if [ -f "$F" ]; then S=$(wc -c < "$F"); [ "$S" -gt "$BS" ] && BS=$S && BEST=$F; fi; done
  IFS=$OLDIFS
  if [ -n "$BEST" ]; then C=$(curl -sk -m 120 -o /dev/null -w "%{http_code}" -X POST -H "X-Plex-Token: $T" --data-binary @"$BEST" "https://127.0.0.1:32400/library/metadata/$RK/posters"); echo "$RK $C $BEST"; else echo "$RK none"; fi
done'''
sys.stdout.write(subprocess.run(["ssh", "nas", remote], input=tok + "\n" + "\n".join(lines) + "\n", capture_output=True, text=True).stdout)
