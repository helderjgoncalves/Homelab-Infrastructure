"""Version rules. No Docker and no mail."""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEMVER = re.compile(r"\d+(?:\.\d+){1,5}")
# A beta's tag, such as 2.0.0-beta.1 or 2026.11.0b0: the version it leads to, and a suffix.
PRERELEASE = re.compile(r"v?(\d+(?:\.\d+){1,5})[-.+]?[A-Za-z][\w.+-]*")
USER_AGENT = "homelab-updates"
# Tailscale's own package server, stable track only. Unstable builds are on /unstable/ and carry an odd minor.
TAILSCALE_STABLE = "https://pkgs.tailscale.com/stable/"
# `uname -m` of the NAS -> the QPKGs key of its package. Any other CPU gets nothing rather than a guess.
TAILSCALE_ARCH = {"x86_64": "x86_64", "aarch64": "arm_64"}
# Plex's public feed names only public releases; beta (Plex Pass) builds need an account token.
PLEX_FEED = "https://plex.tv/api/downloads/5.json"
PLEX_FILES = "https://downloads.plex.tv/plex-media-server-new/"
# `uname -m` of the NAS -> the arch in the name of its QNAP package.
PLEX_ARCH = {"x86_64": "x86_64", "aarch64": "aarch64"}


@dataclass(frozen=True)
class Release:
    version: tuple[int, ...]
    tag: str
    published: datetime | None
    prerelease: bool = False
    draft: bool = False
    # The release notes, from GitHub. Docker Hub tags have none.
    notes: str = ""


def parse_version(value: str) -> tuple[int, ...] | None:
    text = value.strip()
    if text.startswith("v"):
        text = text[1:]
    if not SEMVER.fullmatch(text):
        return None
    return tuple(int(part) for part in text.split("."))


def newer(left: tuple[int, ...], right: tuple[int, ...]) -> bool:
    size = max(len(left), len(right))
    return _pad(left, size) > _pad(right, size)


def _pad(version: tuple[int, ...], size: int) -> tuple[int, ...]:
    return version + (0,) * (size - len(version))


def choose(current: str, releases: list[Release], now: datetime, pin_minor: bool = False, wait: timedelta = timedelta(0)) -> tuple[str | None, Release | None]:
    """Return (tag to install, newer release that is not installed).

    A x.y.0 release is eligible `wait` after it was published. Any patch,
    including a patch of a newer minor, is eligible immediately. With
    `pin_minor`, only patches of the running minor are; the newest other
    minor is returned as not installed. A newer major is never installed; it
    is returned when no minor is.
    """
    current_version = parse_version(current)
    if current_version is None:
        return None, None
    best: Release | None = None
    waiting: Release | None = None
    major: Release | None = None
    for release in releases:
        if release.prerelease or release.draft or not release.version:
            continue
        if not newer(release.version, current_version):
            continue
        if release.version[0] != current_version[0]:
            if release.version[0] > current_version[0] and (major is None or newer(release.version, major.version)):
                major = release
            continue
        if pin_minor and _minor(release.version) != _minor(current_version):
            if waiting is None or newer(release.version, waiting.version):
                waiting = release
            continue
        if _eligible(current_version, release, now, wait):
            if best is None or newer(release.version, best.version):
                best = release
        elif _is_new_minor(current_version, release) and (waiting is None or newer(release.version, waiting.version)):
            waiting = release
    if waiting is not None and best is not None and waiting.version[1] <= best.version[1]:
        waiting = None
    return (best.tag if best else None), waiting or major


def _eligible(current: tuple[int, ...], release: Release, now: datetime, wait: timedelta) -> bool:
    if not _is_new_minor(current, release) or not wait:
        return True
    if release.published is None:
        return False
    return now - release.published >= wait


def _minor(version: tuple[int, ...]) -> int:
    return version[1] if len(version) > 1 else 0


def _is_new_minor(current: tuple[int, ...], release: Release) -> bool:
    patch = release.version[2] if len(release.version) > 2 else 0
    return _minor(release.version) != _minor(current) and patch == 0


def wait_note(release: Release, wait: timedelta) -> str:
    if release.published is None:
        return f"{release.tag} is a new minor and its publish date could not be read, so it waits"
    eligible = (release.published + wait).date().isoformat()
    return f"{release.tag} published {release.published.date().isoformat()}, eligible {eligible}"


def latest_stable(releases: list[Release]) -> Release | None:
    best: Release | None = None
    for release in releases:
        if release.prerelease or release.draft or not release.version:
            continue
        if best is None or newer(release.version, best.version):
            best = release
    return best


def github_releases(repo: str) -> list[Release]:
    payload = _get_json(
        f"https://api.github.com/repos/{repo}/releases?per_page=100",
        {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
    )
    releases: list[Release] = []
    for item in payload:
        tag = item.get("tag_name", "")
        prerelease = bool(item.get("prerelease"))
        version = parse_version(tag)
        if version is None and prerelease:
            match = PRERELEASE.fullmatch(tag.strip())
            version = parse_version(match.group(1)) if match else None
        if version is None:
            continue
        published = item.get("published_at")
        releases.append(Release(
            version=version,
            tag=item["tag_name"],
            published=_parse_time(published) if published else None,
            prerelease=prerelease,
            draft=bool(item.get("draft")),
            notes=str(item.get("body") or ""),
        ))
    return releases


def hub_tags(repository: str, suffix: str = "") -> list[Release]:
    """Tags that are versions. With `suffix`, such as `-alpine`, only tags of that variant, read without it."""
    releases: list[Release] = []
    for page in (1, 2, 3):
        payload = _get_json(f"https://hub.docker.com/v2/repositories/{repository}/tags?page_size=100&page={page}")
        for item in payload.get("results", []):
            name = item.get("name", "")
            if suffix and not name.endswith(suffix):
                continue
            version = parse_version(name.removesuffix(suffix) if suffix else name)
            if version is None:
                continue
            published = item.get("last_updated")
            releases.append(Release(
                version=version,
                tag=item["name"],
                published=_parse_time(published) if published else None,
            ))
        if not payload.get("next"):
            break
    return releases


def plex_stable(machine: str) -> Package | None:
    """The QNAP package Plex's public feed offers a NAS whose `uname -m` is `machine`."""
    arch = PLEX_ARCH.get(machine)
    if arch is None:
        raise ValueError(f"Plex has no QNAP package this updater knows for a {machine or 'unknown'} CPU")
    return plex_package(_get_json(PLEX_FEED), arch)


def plex_package(payload: dict, arch: str) -> Package | None:
    """None unless the feed names a full version (1.43.6.11212-fa660d0cd) and a QNAP file of exactly that version and CPU,
    with its SHA-1."""
    qnap = (payload.get("nas") or {}).get("QNAP") or {}
    tag = str(qnap.get("version") or "")
    version = parse_version(tag.split("-", 1)[0])
    if version is None or len(version) < 4:
        return None
    url = f"{PLEX_FILES}{tag}/qnap/PlexMediaServer-{tag}-{arch}.qpkg"
    for item in qnap.get("releases") or []:
        sha1 = str(item.get("checksum") or "").lower()
        if item.get("build") == f"linux-{arch}" and item.get("url") == url and re.fullmatch(r"[0-9a-f]{40}", sha1):
            return Package(version, tag, arch, url, sha1)
    return None


@dataclass(frozen=True)
class Firmware:
    """A QTS build: version, build counter and build date. A rebuild of the same version is newer."""

    version: str
    number: str
    build: str
    url: str = ""

    @property
    def order(self) -> tuple[int, ...] | None:
        version = parse_version(self.version)
        if version is None or not self.number.isdigit():
            return None
        return (*_pad(version, 3), int(self.number), int(self.build) if self.build.isdigit() else 0)

    @property
    def label(self) -> str:
        text = f"{self.version}.{self.number}"
        return f"{text} build {self.build}" if self.build else text


def qts_public(feed: str, model: str) -> Firmware | None:
    """The firmware QTS Live Update offers this model, from the feed QTS itself reads."""
    request = urllib.request.Request(feed, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return qts_firmware(response.read(), model)


def qts_firmware(document: bytes, model: str) -> Firmware | None:
    for entry in ElementTree.fromstring(document).iter("model"):
        products = [name.strip() for name in (entry.findtext("productName") or "").split(",")]
        if model != (entry.findtext("modelName") or "").strip() and model not in products:
            continue
        firmware = entry.find("firmware")
        if firmware is None:
            return None
        return Firmware(
            (firmware.findtext("version") or "").strip(),
            (firmware.findtext("number") or "").strip(),
            (firmware.findtext("buildNumber") or "").strip(),
            (firmware.findtext("updateInfoURL") or "").strip(),
        )
    return None


@dataclass(frozen=True)
class Package:
    """A QNAP package on a stable track, for one CPU. Plex's feed gives its SHA-1; Tailscale publishes a SHA-256 next to it."""

    version: tuple[int, ...]
    tag: str
    arch: str
    url: str
    sha1: str = ""

    @property
    def file(self) -> str:
        return self.url.rsplit("/", 1)[-1]


def tailscale_stable(machine: str) -> Package | None:
    """The package the stable track offers a NAS whose `uname -m` is `machine`."""
    arch = TAILSCALE_ARCH.get(machine)
    if arch is None:
        raise ValueError(f"Tailscale has no QNAP package this updater knows for a {machine or 'unknown'} CPU")
    return tailscale_package(_get_json(f"{TAILSCALE_STABLE}?mode=json"), arch)


def tailscale_package(payload: dict, arch: str) -> Package | None:
    """None unless the feed names a stable version and a file for exactly that version and CPU."""
    tag = str(payload.get("QPKGsVersion") or "")
    version = parse_version(tag)
    file = str((payload.get("QPKGs") or {}).get(arch) or "")
    if version is None or len(version) < 3 or version[1] % 2 or file != f"Tailscale_{tag}_{arch}.qpkg":
        return None
    return Package(version, tag, arch, TAILSCALE_STABLE + file)


def download(package: Package, target: Path) -> None:
    """Fetch the package to `target`, checked against its SHA-1 or the SHA-256 published next to it. Nothing is left on a mismatch."""
    if package.sha1:
        expected, digest, kind = package.sha1, hashlib.sha1(), "SHA-1"
    else:
        request = urllib.request.Request(f"{package.url}.sha256", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            words = response.read().decode(errors="replace").split()
        expected, digest, kind = words[0].lower() if words else "", hashlib.sha256(), "SHA-256"
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(f"{package.file}.sha256 is not a SHA-256")
    partial = target.with_name(target.name + ".part")
    try:
        request = urllib.request.Request(package.url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response, partial.open("wb") as handle:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                handle.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError(f"{package.file} does not match its {kind}")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)


def names_build(header: bytes, name: str, version: str, machine: str) -> bool:
    """Whether the package's own install script, at the start of the file, is `name` `version` for this CPU. QNAP's script
    names them in its error messages and its CPU check."""
    text = header.decode(errors="replace")
    return f'"{name}" "{version}"' in text and f'"$cpu_arch" "{machine}"' in text


def normalize_image(ref: str) -> str:
    text = ref.strip()
    for prefix in ("docker.io/", "index.docker.io/"):
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _get_json(url: str, headers: dict[str, str] | None = None):
    request = urllib.request.Request(url, headers=headers or {"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)
