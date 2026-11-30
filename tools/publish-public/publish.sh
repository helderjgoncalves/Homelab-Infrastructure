#!/usr/bin/env bash
# Builds the public tree (publish.py), scans it with gitleaks, and either keeps
# it for review or commits it on top of the public repo's main.
#
#   publish.sh --out <dir>          dry run: write the tree to <dir>, push nothing
#   publish.sh --push <repo-url>    one "Publish" commit on the public main, plain push
#
# The public history is snapshots: no private commit, message or author is
# ever pushed. GITLEAKS names the gitleaks binary (default: gitleaks on PATH).
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
gitleaks=${GITLEAKS:-gitleaks}

usage() {
  echo "usage: $0 --out <dir> | --push <repo-url>" >&2
  exit 2
}

[ $# -eq 2 ] || usage
mode=$1
target=$2
case $mode in
  --out | --push) ;;
  *) usage ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

python3 "$here/publish.py" "$work/tree"
"$gitleaks" dir "$work/tree" --no-banner --redact

if [ "$mode" = --out ]; then
  [ ! -e "$target" ] || { echo "publish: $target already exists" >&2; exit 2; }
  mv "$work/tree" "$target"
  echo "publish: dry run in $target"
  exit 0
fi

git clone --quiet --depth 1 "$target" "$work/public" 2>/dev/null || {
  echo "publish: cannot clone $target" >&2
  exit 1
}
cd "$work/public"
git checkout --quiet -B main
git rm -r --quiet --ignore-unmatch -- .
cp -R "$work/tree/." .
# The tree is exactly what is published. --force: .gitignore must not drop
# files (on a case-insensitive Mac, "Icon?" matches updates/icons/).
git add -A --force

if git diff --cached --quiet; then
  echo "publish: public main already matches"
  exit 0
fi

# "Publish 2026-11-30: updates (3), media-automation (1)", from public paths only.
areas=$(git diff --cached --name-only | awk -F/ '{ print (NF > 1 ? $1 : "root") }' \
  | sort | uniq -c | awk '{ printf "%s%s (%s)", sep, $2, $1; sep = ", " }')
git -c user.name="homelab publisher" \
  -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit --quiet -m "Publish $(date -u +%Y-%m-%d): $areas"
git push --quiet origin HEAD:main
echo "publish: pushed $(git rev-parse --short HEAD)"
