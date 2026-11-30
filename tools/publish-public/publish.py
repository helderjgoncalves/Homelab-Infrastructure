#!/usr/bin/env python3
"""Write the public tree of this repo into a directory, then check it for leaks.

Only paths that paths.txt allows are exported. In each file, private blocks
are cut, public blocks are shown, and the values in replacements.txt become
placeholders. Files under fake/ stand in for private configs at the same
path, with invented values. A Markdown link to a path that is not published
becomes plain text. The leak guard then fails the run if a real value, a
forbidden pattern, a leftover marker or a path that must never be public is
left, in the fakes too.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import posixpath
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
FAKES = HERE / "fake"

# Never published, not even as a fake.
SECRETS = re.compile(r"(^|/)\.env$")
# Whatever paths.txt says, these real paths never leave the private repo.
NEVER = [
    SECRETS,
    re.compile(r"^tools/publish-public/(replacements|forbidden)\.txt$"),
    re.compile(r"^tools/publish-public/fake/"),
    re.compile(r"^traefik/dynamic/"),
    re.compile(r"^homeassistant/(?!docker-compose\.yml$)"),
    re.compile(r"^\.github/(?!workflows/validate\.yml$)"),
]

# A marker is a whole line (indentation aside); the same text inside a line is
# just text. opening line -> (closing line, keep what is between).
BLOCKS = {
    "<!-- private -->": ("<!-- /private -->", False),
    "# private": ("# /private", False),
    "<!-- public": ("public -->", True),
}
MARKER_LINES = set(BLOCKS) | {closing for closing, _ in BLOCKS.values()}

LINK = re.compile(r"(!?)\[([^\]\n]*)\]\(([^)\s]+)\)")
EXTERNAL = re.compile(r"^([a-z][a-z0-9+.-]*:|#|/)", re.IGNORECASE)


class PublishError(Exception):
    pass


@dataclass(frozen=True)
class Rule:
    exclude: bool
    parts: tuple[str, ...]
    folder: bool

    def matches(self, path: str) -> bool:
        have = path.split("/")
        if self.folder:
            if len(have) <= len(self.parts):
                return False
            have = have[: len(self.parts)]
        return len(have) == len(self.parts) and all(
            fnmatch.fnmatchcase(segment, pattern) for segment, pattern in zip(have, self.parts)
        )


@dataclass(frozen=True)
class Replacement:
    line: int
    pattern: re.Pattern[str]
    placeholder: str | Callable[[re.Match[str]], str]


def subnet_shuffle(line: int, prefix: str, seed: str) -> Replacement:
    """prefix.N becomes 10.a.b.M: a fixed /24 and a shuffled host, both from the seed.

    Hashes, not random: the same on every machine and Python, so a publish
    only changes what changed. "prefix.x" keeps its x.
    """

    def digest(value: str) -> bytes:
        return hashlib.sha256(f"{seed}:{value}".encode()).digest()

    subnet = digest("subnet")
    network = f"10.{subnet[0]}.{subnet[1]}"
    shuffled = sorted(range(1, 255), key=lambda host: digest(str(host)))
    hosts = {str(real): str(fake) for real, fake in zip(range(1, 255), shuffled)}
    hosts.update({"0": "0", "255": "255", "x": "x"})

    def fake(match: re.Match[str]) -> str:
        return f"{network}.{hosts.get(match.group(1), match.group(1))}"

    pattern = re.compile(re.escape(prefix) + r"\.(25[0-5]|2[0-4]\d|1?\d?\d|x\b)(?!\d)")
    return Replacement(line, pattern, fake)


def meaningful_lines(path: Path) -> list[tuple[int, str]]:
    lines = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            lines.append((number, line))
    return lines


def load_rules(path: Path) -> list[Rule]:
    rules = []
    for _, line in meaningful_lines(path):
        exclude = line.startswith("!")
        pattern = line[1:] if exclude else line
        rules.append(Rule(exclude, tuple(pattern.rstrip("/").split("/")), pattern.endswith("/")))
    return rules


def load_replacements(path: Path) -> list[Replacement]:
    replacements = []
    for number, line in meaningful_lines(path):
        if "==>" not in line:
            raise PublishError(f"{path.name}:{number}: expected 'value==>placeholder'")
        value, placeholder = line.split("==>", 1)
        if value.startswith("subnet:"):
            if not placeholder.startswith("seed:") or len(placeholder) < len("seed:") + 8:
                raise PublishError(f"{path.name}:{number}: expected 'subnet:<a.b.c>==>seed:<secret>'")
            replacements.append(subnet_shuffle(number, value[len("subnet:"):], placeholder[len("seed:"):]))
            continue
        if value.startswith("regex:"):
            pattern = re.compile(value[len("regex:"):])
        else:
            pattern = re.compile(re.escape(value), re.IGNORECASE)
            placeholder = placeholder.replace("\\", "\\\\")
        replacements.append(Replacement(number, pattern, placeholder))
    return replacements


def load_forbidden(path: Path) -> list[tuple[int, re.Pattern[str]]]:
    return [(number, re.compile(line, re.IGNORECASE)) for number, line in meaningful_lines(path)]


def published(rules: list[Rule], path: str) -> bool:
    verdict = False
    for rule in rules:
        if rule.matches(path):
            verdict = not rule.exclude
    return verdict


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def tree(rev: str) -> list[tuple[str, str, str]]:
    """(mode, object, path) of every blob at rev; submodules have no blob and are skipped."""
    entries = []
    for record in git("ls-tree", "-r", "-z", rev).split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        mode, kind, obj = meta.decode().split()
        if kind == "blob":
            entries.append((mode, obj, path.decode()))
    return entries


def resolve_blocks(path: str, text: str) -> str:
    kept: list[str] = []
    block: tuple[str, bool] | None = None
    opened_at = 0
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        stripped = line.strip()
        if block is None and stripped in BLOCKS:
            block, opened_at = BLOCKS[stripped], number
        elif block is not None and stripped == block[0]:
            block = None
        elif block is None or block[1]:
            kept.append(line)
    if block is not None:
        raise PublishError(f"{path}:{opened_at}: block is never closed")
    return "".join(kept)


def transform(path: str, data: bytes, replacements: list[Replacement]) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    text = resolve_blocks(path, text)
    for replacement in replacements:
        text = replacement.pattern.sub(replacement.placeholder, text)
    return text.encode("utf-8")


def unlink_private(path: str, text: str, files: dict[str, bytes]) -> str:
    """Turn links to paths that are not published into their text."""
    folder = posixpath.dirname(path)

    def target_exists(target: str) -> bool:
        resolved = posixpath.normpath(posixpath.join(folder, target.split("#", 1)[0]))
        if resolved == "." or resolved.startswith("../"):
            return True
        return resolved in files or any(name.startswith(resolved + "/") for name in files)

    def fix(match: re.Match[str]) -> str:
        image, label, target = match.groups()
        if EXTERNAL.match(target) or target_exists(target):
            return match.group(0)
        return label if not image else ""

    return LINK.sub(fix, text)


def guard(
    files: dict[str, bytes],
    fakes: set[str],
    rules: list[Rule],
    replacements: list[Replacement],
    forbidden: list[tuple[int, re.Pattern[str]]],
) -> list[str]:
    """Every leak found, named by file, line and rule, never by the value itself."""
    findings = []
    checks = [(f"replacements.txt:{r.line}", r.pattern) for r in replacements]
    checks += [(f"forbidden.txt:{number}", pattern) for number, pattern in forbidden]
    for path, data in sorted(files.items()):
        if path in fakes:
            if SECRETS.search(path):
                findings.append(f"{path}: must never be published")
        else:
            if not published(rules, path):
                findings.append(f"{path}: not in paths.txt")
            if any(never.search(path) for never in NEVER):
                findings.append(f"{path}: must never be published")
        lines = data.decode("utf-8", errors="replace").splitlines()
        for number, line in enumerate(lines, 1):
            if line.strip() in MARKER_LINES:
                findings.append(f"{path}:{number}: leftover marker")
            for name, pattern in checks:
                if pattern.search(line):
                    findings.append(f"{path}:{number}: {name}")
    return findings


def export(rev: str, out: Path) -> dict[str, bytes]:
    rules = load_rules(HERE / "paths.txt")
    replacements = load_replacements(HERE / "replacements.txt")
    forbidden = load_forbidden(HERE / "forbidden.txt")

    files: dict[str, bytes] = {}
    modes: dict[str, str] = {}
    for mode, obj, path in tree(rev):
        if not published(rules, path):
            continue
        if mode == "120000":
            raise PublishError(f"{path}: symlinks are not published")
        files[path] = transform(path, git("cat-file", "blob", obj), replacements)
        modes[path] = mode

    fakes = set()
    for source in sorted(FAKES.rglob("*")) if FAKES.is_dir() else []:
        if not source.is_file():
            continue
        path = source.relative_to(FAKES).as_posix()
        if path in files:
            raise PublishError(f"fake/{path} would replace a published file")
        files[path] = transform(f"fake/{path}", source.read_bytes(), replacements)
        modes[path] = "100644"
        fakes.add(path)

    for path in [name for name in files if name.endswith(".md")]:
        files[path] = unlink_private(path, files[path].decode("utf-8"), files).encode("utf-8")

    findings = guard(files, fakes, rules, replacements, forbidden)
    if findings:
        raise PublishError("leak guard:\n  " + "\n  ".join(findings))

    out.mkdir(parents=True)
    for path, data in files.items():
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if modes[path] == "100755" else 0o644)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help="directory to create; must not exist")
    parser.add_argument("--rev", default="HEAD", help="private commit to publish (default HEAD)")
    args = parser.parse_args()
    if args.out.exists():
        print(f"publish: {args.out} already exists", file=sys.stderr)
        return 2
    try:
        files = export(args.rev, args.out)
    except PublishError as error:
        print(f"publish: {error}", file=sys.stderr)
        return 1
    print(f"publish: {len(files)} files, leak guard passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
