"""The Updates box at the top of Homer: the releases to install by hand, then what was updated in the last week.

Homer fetches homer/assets/updates.json (message.url in its config.yml) and shows the box only while it has a content, so a
quiet week writes empty strings and the box goes away. custom.css keeps it above the services, closed to one line.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from . import jobs
from .config import App, Config
from .mail import ICON_URL, ICONS, TITLES, Bump, Notice, _bump_detail
from .runtime import HERE, STACKS, Docker, DockerError

BOARD = STACKS / "homer" / "assets" / "updates.json"
PENDING = HERE / "state" / "board-pending.tsv"
RECENT = HERE / "state" / "board-recent.tsv"
# What each app ran at the last run, and its version: an install the updater didn't make went in by hand.
RUNNING = HERE / "state" / "board-running.tsv"
DAYS = 7
# A release no longer listed while its app runs the same install, as when its check failed or its stack sleeps, stays this long.
STALE_DAYS = 14
# Goes in by itself, or is not decided yet.
WAITING = {"auto", "wait", "pending", "busy"}
NOTE_LENGTH = 220
# Each tag's tone, as in the mail: green when Workers AI let it in, amber for a break, blue for a hand or a shadow verdict.
TONES = {"Safe · AI": "ok", "Breaking · AI": "warn", "Breaking": "warn", "By hand": "info", "Shadow": "info"}
# update.sh reads the version of each app that is not a container.
HOST_VERSION = {"qts": ("QTS_VERSION", "QTS_BUILD"), "plex": ("PLEX_VERSION",), "tailscale": ("TAILSCALE_VERSION",)}
FIELDS = 8


@dataclass(frozen=True)
class Pending:
    key: str
    running: str
    available: str
    url: str
    note: str
    tag: str
    # The image or host version the app ran when the release was listed: once it changes, the release went in by hand.
    install: str
    seen: date


@dataclass(frozen=True)
class Done:
    day: date
    key: str
    before: str
    after: str
    url: str
    # "ai" when Workers AI let it go in by itself, "hand" when it was installed by hand.
    how: str = ""


def update(docker: Docker, config: Config, notices: list[Notice], bumps: list[Bump], today: date) -> list[Bump]:
    """Writes the box, and returns the installs it found were made by hand since the last run, for the Sunday mail."""
    if not BOARD.parent.is_dir():
        return []
    recent = [item for item in _load_recent() if 0 <= (today - item.day).days < DAYS]
    recent += [Done(today, bump.key, bump.before, bump.after, bump.url, "ai" if bump.reason else "") for bump in bumps]
    known = len(recent)
    bumped = {bump.key for bump in bumps}
    rows: dict[str, Pending] = {}
    for notice in notices:
        if not notice.by_hand or notice.verdict in WAITING:
            continue
        rows[notice.key] = Pending(
            notice.key, notice.running, notice.available, notice.url, _short(notice.note), notice.tag[0],
            _install(docker, config.apps.get(notice.key)), today,
        )
    # Listed in another state, such as waiting out its days or going in by itself: nothing is left to install by hand.
    listed = {notice.key for notice in notices}
    moved = set()
    for key, row in _load_pending().items():
        if key in rows or key in bumped or key in listed:
            continue
        now = _install(docker, config.apps.get(key))
        if row.install and now and now != row.install:
            recent.append(Done(today, key, row.running, row.available, row.url, "hand"))
            moved.add(key)
        elif (today - row.seen).days < STALE_DAYS:
            rows[key] = row
    # Any other app that runs a new install the updater didn't make, such as a release it never listed, went in by hand too.
    running = _load_running()
    for key, app in config.apps.items():
        # update.sh reads a host app's version before the run, so after the updater installs one it is the old one.
        if key in bumped and not app.containers:
            running.pop(key, None)
            continue
        install, version = _running(docker, app)
        if not install:
            continue
        before = running.get(key)
        if before and before[0] != install and key not in bumped and key not in moved:
            recent.append(Done(today, key, before[1], version, jobs.release_url(app, version) if version else "", "hand"))
        running[key] = (install, version)
    _save(rows, recent, running)
    _publish(render(list(rows.values()), recent, today))
    return [Bump(item.key, item.before, item.after, item.url, hand=True) for item in recent[known:]]


def render(rows: list[Pending], recent: list[Done], today: date) -> dict[str, str]:
    done = _latest(recent)
    if not rows and not done:
        return {"title": "", "content": ""}
    parts = []
    if rows:
        parts.append(_label("To install by hand"))
        parts.append(_list(_pending_item(row) for row in sorted(rows, key=lambda row: _title(row.key).lower())))
    if done:
        parts.append(_label("Updated in the last 7 days"))
        parts.append(_list(_done_item(item, today) for item in done))
    counts = []
    if rows:
        counts.append(f'<span class="updates-pending">{_count(len(rows), "to install by hand")}</span>')
    if done:
        counts.append(_count(len(done), "updated in the last 7 days", noun=False))
    summary = '<i class="fas fa-arrows-rotate"></i>' + '<span class="updates-dot">·</span>'.join(counts)
    box = "updates-box has-pending" if rows else "updates-box"
    # No title: Homer then draws no header, and the box stays one closed line above the services until it is opened.
    return {
        "title": "",
        "content": f'<details class="{box}"><summary>{summary}</summary>{"".join(parts)}</details>',
    }


def _count(number: int, what: str, noun: bool = True) -> str:
    if not noun:
        return f"{number} {what}"
    return f"{number} {'update' if number == 1 else 'updates'} {what}"


def _latest(recent: list[Done]) -> list[Done]:
    """One line an app, newest first: from what it ran before its first update of the week to its last."""
    by_key: dict[str, Done] = {}
    for item in sorted(recent, key=lambda item: item.day):
        first = by_key.get(item.key)
        by_key[item.key] = replace(item, before=first.before) if first else item
    return sorted(by_key.values(), key=lambda item: (-item.day.toordinal(), _title(item.key).lower()))


def _pending_item(row: Pending) -> str:
    version = f"{_escape(row.running)} → {_link(row.url, row.available)}" if row.running else _link(row.url, row.available)
    tag = _tag(row.tag)
    note = f'<div class="updates-note">{_escape(row.note)}</div>' if row.note else ""
    return _item(row.key, f'<span class="updates-version">{version}</span>{tag}{note}')


def _done_item(item: Done, today: date) -> str:
    version = _link(item.url, _bump_detail(Bump(item.key, item.before, item.after)))
    tag = _tag({"ai": "Safe · AI", "hand": "By hand"}.get(item.how, ""))
    return _item(item.key, f'<span class="updates-version">{version}</span>{tag}<span class="updates-when">{_when(item.day, today)}</span>')


def _tag(label: str) -> str:
    if not label:
        return ""
    return f'<span class="updates-tag tone-{TONES.get(label, "quiet")}">{_escape(label)}</span>'


def _item(key: str, rest: str) -> str:
    icon = f'<img class="updates-icon" src="{ICON_URL}/{key}.png" alt="">' if (ICONS / f"{key}.png").is_file() else ""
    return f'<li>{icon}<span class="updates-name">{_escape(_title(key))}</span>{rest}</li>'


def _list(items) -> str:
    return f'<ul>{"".join(items)}</ul>'


def _label(text: str) -> str:
    return f'<p class="updates-label">{_escape(text)}</p>'


def _link(url: str, label: str) -> str:
    if not url.startswith(("https://", "http://")):
        return _escape(label)
    return f'<a href="{_escape(url)}" target="_blank" rel="noreferrer">{_escape(label)}</a>'


def _when(day: date, today: date) -> str:
    days = (today - day).days
    if days <= 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    return day.strftime("%a")


def _title(key: str) -> str:
    return TITLES.get(key, key)


def _short(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= NOTE_LENGTH:
        return text
    return text[:NOTE_LENGTH].rsplit(" ", 1)[0].rstrip(",;:.") + "…"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _install(docker: Docker, app: App | None) -> str:
    """What the app runs now, or "" when that can't be read."""
    if app is None:
        return ""
    if not app.containers:
        return "-".join(os.environ.get(name, "").strip() for name in HOST_VERSION.get(app.releases, ())).strip("-")
    try:
        return docker.inspect(app.main).image_id
    except DockerError:
        return ""


def _running(docker: Docker, app: App) -> tuple[str, str]:
    """The app's install and its version, or two empty strings when they can't be read."""
    if not app.containers:
        install = _install(docker, app)
        return install, install
    try:
        info = docker.inspect(app.main)
    except DockerError:
        return "", ""
    return info.image_id, jobs._version(docker, app, info)


def _load_running() -> dict[str, tuple[str, str]]:
    return {parts[0]: (parts[1], parts[2]) for parts in _lines(RUNNING) if len(parts) == 3 and parts[1]}


def _load_pending() -> dict[str, Pending]:
    rows = {}
    for parts in _lines(PENDING):
        if len(parts) != FIELDS:
            continue
        try:
            seen = date.fromisoformat(parts[7])
        except ValueError:
            continue
        rows[parts[0]] = Pending(*parts[:7], seen)
    return rows


def _load_recent() -> list[Done]:
    recent = []
    for parts in _lines(RECENT):
        if len(parts) != 6:
            continue
        try:
            day = date.fromisoformat(parts[0])
        except ValueError:
            continue
        recent.append(Done(day, *parts[1:]))
    return recent


def _lines(path: Path) -> list[list[str]]:
    if not path.is_file():
        return []
    return [line.split("\t") for line in path.read_text().splitlines()]


def _save(rows: dict[str, Pending], recent: list[Done], running: dict[str, tuple[str, str]]) -> None:
    _write(PENDING, "".join(
        "\t".join((row.key, row.running, row.available, row.url, row.note, row.tag, row.install, row.seen.isoformat())) + "\n"
        for row in rows.values()
    ))
    _write(RECENT, "".join(
        "\t".join((item.day.isoformat(), item.key, item.before, item.after, item.url, item.how)) + "\n" for item in recent
    ))
    _write(RUNNING, "".join(f"{key}\t{install}\t{version}\n" for key, (install, version) in sorted(running.items())))


def _publish(box: dict[str, str]) -> None:
    _write(BOARD, json.dumps(box, ensure_ascii=False, indent=2) + "\n")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text)
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)
