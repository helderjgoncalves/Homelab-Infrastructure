"""Plex's QNAP package: its public feed, the download, and the morning that installs it while nobody watches."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from updater import jobs
from updater import releases
from updater.jobs import Morning, Outcome
from updater.mail import Bump, Notice
from updater.releases import Package, download, names_build, plex_package, plex_stable
from updater.runtime import DockerError
from tests.support import (
    APPS,
    CONFIG,
)


TAG = "1.43.7.11300-abc123def"
FILES = "https://downloads.plex.tv/plex-media-server-new/"
SHA1 = "4a2003152763950f77ed39a6acb00d7b8fde94cd"
FEED = {"nas": {"QNAP": {
    "version": TAG,
    "release_date": 1795453056,
    "releases": [
        {"build": "linux-aarch64", "distro": "qnap", "checksum": "ba0a09795b7554d79ad5e886ee766a42f993b36a",
         "url": f"{FILES}{TAG}/qnap/PlexMediaServer-{TAG}-aarch64.qpkg"},
        {"build": "linux-x86_64", "distro": "qnap", "checksum": SHA1.upper(), "url": f"{FILES}{TAG}/qnap/PlexMediaServer-{TAG}-x86_64.qpkg"},
    ],
}}}
PACKAGE = Package((1, 43, 7, 11300), TAG, "x86_64", f"{FILES}{TAG}/qnap/PlexMediaServer-{TAG}-x86_64.qpkg", SHA1)
# The start of Plex's own install script, as QNAP's packager writes it.
HEADER = (
    b'#!/bin/sh\n/usr/local/sbin/notify send -A A039 -C C001 -M 51 -l error -t 3 "[{0}] {1} {2} install failed due to the '
    b'platform is incompatible." "App Center" "Plex Media Server" "1.43.7"\n'
    b'[ $(/usr/bin/expr match "$cpu_arch" "x86_64") -ne 0 ] || return 1\n'
)
RUNNING = {"PLEX_VERSION": "1.43.6.11212-fa660d0cd"}


def status(version: str | None = TAG, *playing: tuple[str, str], transcodes: int = 0, private: bool = False) -> str:
    """What PLEX_STATUS prints: Plex's identity (None when it does not answer), who plays what, and the transcoder sessions.
    `private` is a Plex that refuses the token, so both session answers are null."""
    identity = {"MediaContainer": {"size": 0, "claimed": True, "version": version}} if version else None
    sessions = {"MediaContainer": {"size": len(playing), **({"Metadata": [
        {"type": "episode", "User": {"title": user}, "Player": {"title": device, "product": "Plex for Android"}} for user, device in playing
    ]} if playing else {})}}
    transcoder = {"MediaContainer": {"size": transcodes}}
    return json.dumps({"identity": identity, "sessions": None if private else sessions, "transcodes": None if private else transcoder})


IDLE = status("1.43.6.11212-fa660d0cd")
INSTALLED = "Install QNAP package on TS-NAS...\nupdates: version 1.43.7\n"


class FeedTests(unittest.TestCase):
    def test_the_qnap_file_for_this_cpu_with_its_sha1(self):
        self.assertEqual(plex_package(FEED, "x86_64"), PACKAGE)
        self.assertEqual(PACKAGE.file, f"PlexMediaServer-{TAG}-x86_64.qpkg")
        self.assertEqual(plex_package(FEED, "aarch64").file, f"PlexMediaServer-{TAG}-aarch64.qpkg")

    def test_anything_but_exactly_this_version_and_cpu_from_plex_is_refused(self):
        x86 = FEED["nas"]["QNAP"]["releases"][1]

        def feed(**changes):
            return {"nas": {"QNAP": {**FEED["nas"]["QNAP"], "releases": [{**x86, **changes}]}}}

        cases = {
            "another host": feed(url=x86["url"].replace("downloads.plex.tv", "downloads.example.test")),
            "another version's file": feed(url=x86["url"].replace("11300", "11299")),
            "another cpu's build": feed(build="linux-aarch64"),
            "no sha1": feed(checksum=""),
            "a sha256": feed(checksum="a" * 64),
            "a short version": {"nas": {"QNAP": {**FEED["nas"]["QNAP"], "version": "1.43.7"}}},
            "no version": {"nas": {"QNAP": {"releases": FEED["nas"]["QNAP"]["releases"]}}},
            "no qnap": {"nas": {"Synology": FEED["nas"]["QNAP"]}},
        }
        for name, payload in cases.items():
            with self.subTest(name):
                self.assertIsNone(plex_package(payload, "x86_64"))

    def test_an_unknown_cpu_is_never_guessed(self):
        with mock.patch.object(releases, "_get_json") as fetched:
            for machine in ("armv7l", "i686", ""):
                with self.subTest(machine=machine), self.assertRaises(ValueError):
                    plex_stable(machine)
        fetched.assert_not_called()
        with mock.patch.object(releases, "_get_json", return_value=FEED) as fetched:
            self.assertEqual(plex_stable("x86_64"), PACKAGE)
        fetched.assert_called_once_with("https://plex.tv/api/downloads/5.json")

    def test_the_install_script_must_name_plex_the_version_qts_lists_and_the_cpu(self):
        self.assertTrue(names_build(HEADER, "Plex Media Server", "1.43.7", "x86_64"))
        self.assertFalse(names_build(HEADER, "Plex Media Server", "1.43.7", "aarch64"))
        self.assertFalse(names_build(HEADER, "Plex Media Server", "1.43.8", "x86_64"))
        self.assertFalse(names_build(HEADER, "Tailscale", "1.43.7", "x86_64"))


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.target = self.dir / PACKAGE.file

    def fetch(self, body: bytes):
        urls = []

        def urlopen(request, timeout):
            urls.append(request.full_url)
            return io.BytesIO(body)

        with mock.patch.object(releases.urllib.request, "urlopen", urlopen):
            download(Package(PACKAGE.version, TAG, "x86_64", PACKAGE.url, hashlib.sha1(b"original").hexdigest()), self.target)
        return urls

    def test_the_feed_sha1_is_used_and_nothing_else_is_fetched(self):
        self.assertEqual(self.fetch(b"original"), [PACKAGE.url])
        self.assertEqual(self.target.read_bytes(), b"original")

    def test_a_package_that_does_not_match_leaves_nothing(self):
        with self.assertRaisesRegex(ValueError, "does not match its SHA-1"):
            self.fetch(b"tampered")
        self.assertEqual(list(self.dir.iterdir()), [])


class HostDocker:
    """run_on_host answers the status script with `statuses` in turn, and the installer with `output`."""

    def __init__(self, output: str = INSTALLED, code: int = 0, error: Exception | None = None, statuses: tuple[str, ...] = (IDLE,),
                 status_error: Exception | None = None):
        self.output, self.code, self.error, self.status_error = output, code, error, status_error
        self.statuses = list(statuses)
        self.ran: list[tuple] = []
        self.asked: list[tuple[str, ...]] = []

    def run_on_host(self, image: str, script: str, *args: str) -> tuple[int, str]:
        if script == jobs.PLEX_STATUS:
            self.asked.append(args)
            if self.status_error:
                raise self.status_error
            return 0, self.statuses.pop(0)
        self.ran.append((image, script, args, Path(args[0]).is_file()))
        if self.error:
            raise self.error
        return self.code, self.output


class PlexTests(unittest.TestCase):
    APP = APPS["plex"]
    WAITS = Notice("plex", "1.43.6.11212", "1.43.7.11300", jobs.PLEX_DOWNLOADS, False, "busy")
    BACK = (str(jobs.PLEX_BACK), TAG)

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for patcher in (mock.patch.object(jobs, "PACKAGES", self.dir), mock.patch.object(jobs.platform, "machine", return_value="x86_64")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def check(self, env: dict[str, str] = RUNNING, found=PACKAGE, morning: Morning | None = None, error: Exception | None = None,
              header: bytes = HEADER):
        notices: list[Notice] = []
        unchecked: list[tuple[str, str]] = []

        def fetch(package, target):
            target.write_bytes(header + b"payload")

        stable = mock.patch.object(jobs, "plex_stable", side_effect=error, return_value=found)
        with mock.patch.dict(os.environ, env), stable as fetched, mock.patch.object(jobs, "download", side_effect=fetch) as downloaded:
            jobs._plex(self.APP, notices, unchecked, morning)
        return notices, unchecked, fetched, downloaded

    def morning(self, docker=None, dry: bool = False, rejected=frozenset()) -> Morning:
        return Morning(docker or HostDocker(), CONFIG, dry, Outcome(), rejected)

    def test_with_nobody_watching_it_is_stopped_updated_and_answers_again(self):
        docker = HostDocker(statuses=(IDLE, status()))
        morning = self.morning(docker)
        notices, unchecked, fetched, _downloaded = self.check(morning=morning)
        fetched.assert_called_once_with("x86_64")
        self.assertEqual((notices, unchecked, morning.outcome.issues), ([], [], []))
        self.assertEqual(morning.outcome.bumps, [Bump("plex", "1.43.6.11212", "1.43.7.11300", jobs.PLEX_DOWNLOADS)])
        [(image, script, args, present)] = docker.ran
        self.assertEqual((image, script, args, present), (jobs.auto.TOOLS, jobs.PLEX_INSTALL, (str(self.dir / PACKAGE.file),), True))
        self.assertEqual(docker.asked, [("1", ""), self.BACK])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_while_someone_watches_it_waits_and_nothing_is_touched(self):
        docker = HostDocker(statuses=(status(TAG, ("helder", "Living Room TV"), ("ana", "iPhone")),))
        notices, _unchecked, _fetched, downloaded = self.check(morning=self.morning(docker))
        self.assertEqual(notices, [self.WAITS])
        downloaded.assert_not_called()
        self.assertEqual(docker.ran, [])
        self.assertEqual(jobs.watching(json.loads(status(TAG, ("helder", "Living Room TV")))), ["helder on Living Room TV"])

    def test_a_download_or_conversion_also_waits(self):
        docker = HostDocker(statuses=(status(TAG, transcodes=1),))
        notices, _unchecked, _fetched, downloaded = self.check(morning=self.morning(docker))
        self.assertEqual(notices, [self.WAITS])
        downloaded.assert_not_called()
        self.assertEqual(jobs.watching(json.loads(status(TAG, transcodes=1))), ["a download or conversion"])

    def test_a_plex_that_does_not_say_who_watches_is_unchecked(self):
        for docker in (HostDocker(statuses=(status(TAG, private=True),)), HostDocker(status_error=DockerError("no socket")),
                       HostDocker(statuses=("not json",))):
            with self.subTest(docker=docker.statuses or docker.status_error):
                notices, unchecked, _fetched, downloaded = self.check(morning=self.morning(docker))
                self.assertEqual((notices, unchecked), ([], [("plex", "Plex did not say who is watching")]))
                downloaded.assert_not_called()

    def test_someone_who_presses_play_meanwhile_is_left_watching(self):
        morning = self.morning(HostDocker("updates: busy\n", 3))
        notices, _unchecked, _fetched, _downloaded = self.check(morning=morning)
        self.assertEqual((notices, morning.outcome.issues, morning.outcome.rejected, morning.outcome.bumps), ([], [], [], []))

    def test_a_plex_that_does_not_come_back_as_the_new_version_is_mailed(self):
        for after, said in ((status(None), "does not answer"), (status("1.43.6.11212-fa660d0cd"), "answers 1.43.6.11212-fa660d0cd")):
            with self.subTest(said=said):
                morning = self.morning(HostDocker(statuses=(IDLE, after)))
                self.check(morning=morning)
                [issue] = morning.outcome.issues
                self.assertIn(f"Plex did not come back as 1.43.7.11300 within 3 minutes: it {said}. Look at it in App Center.", issue.detail)
                self.assertEqual((morning.outcome.bumps, morning.outcome.rejected), ([], [("plex", "1.43.7.11300")]))

    def test_an_install_that_leaves_the_old_version_is_an_issue_and_not_tried_again(self):
        docker = HostDocker("Installation Abort.\nupdates: version 1.43.6\n", statuses=(IDLE, IDLE))
        morning = self.morning(docker)
        self.check(morning=morning)
        [issue] = morning.outcome.issues
        self.assertIn("QTS lists 1.43.6. Its last line: Installation Abort.", issue.detail)
        self.assertIn(PACKAGE.url, issue.detail)
        self.assertNotIn("did not come back", issue.detail)
        self.assertEqual(docker.asked, [("1", ""), (str(jobs.PLEX_BACK), "")])
        self.assertEqual((morning.outcome.bumps, morning.outcome.rejected), ([], [("plex", "1.43.7.11300")]))
        again = self.morning(rejected={("plex", "1.43.7.11300")})
        notices, _unchecked, _fetched, downloaded = self.check(morning=again)
        downloaded.assert_not_called()
        self.assertEqual(notices, [Notice("plex", "1.43.6.11212", "1.43.7.11300", jobs.PLEX_DOWNLOADS)])

    def test_a_failed_install_that_left_plex_down_says_so(self):
        morning = self.morning(HostDocker("updates: version \n", statuses=(IDLE, status(None))))
        self.check(morning=morning)
        self.assertIn("Plex did not come back either; start it in App Center.", morning.outcome.issues[0].detail)

    def test_a_package_for_another_build_is_never_run(self):
        docker = HostDocker()
        morning = self.morning(docker)
        self.check(morning=morning, header=HEADER.replace(b'"x86_64"', b'"aarch64"'))
        self.assertEqual(docker.ran, [])
        self.assertIn("does not say it is Plex Media Server 1.43.7 for a x86_64 CPU", morning.outcome.issues[0].detail)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_script_that_cannot_leave_the_container_cgroups_stops_nothing(self):
        docker = HostDocker("updates: cgroup\n", 4)
        morning = self.morning(docker)
        self.check(morning=morning)
        self.assertIn("could not leave the one-shot container's cgroups, so Plex was not stopped", morning.outcome.issues[0].detail)
        self.assertEqual(len(docker.asked), 1)

    def test_an_installer_that_cannot_start_is_an_issue(self):
        morning = self.morning(HostDocker(error=DockerError("permission denied")))
        self.check(morning=morning)
        self.assertIn("The installer could not be started: permission denied.", morning.outcome.issues[0].detail)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_new_major_is_installed_by_hand(self):
        major = Package((2, 0, 0, 1), "2.0.0.1-aaa", "x86_64", f"{FILES}2.0.0.1-aaa/qnap/PlexMediaServer-2.0.0.1-aaa-x86_64.qpkg", SHA1)
        notices, _unchecked, _fetched, downloaded = self.check(found=major, morning=self.morning())
        self.assertEqual(notices, [Notice("plex", "1.43.6.11212", "2.0.0.1", jobs.PLEX_DOWNLOADS)])
        downloaded.assert_not_called()

    def test_the_sunday_mail_and_a_dry_run_change_nothing(self):
        notices, _unchecked, _fetched, downloaded = self.check()
        self.assertEqual(notices, [Notice("plex", "1.43.6.11212", "1.43.7.11300", jobs.PLEX_DOWNLOADS, False, "auto")])
        docker = HostDocker()
        morning = self.morning(docker, dry=True)
        _notices, _unchecked, _fetched, dry_downloaded = self.check(morning=morning)
        for fetch in (downloaded, dry_downloaded):
            fetch.assert_not_called()
        self.assertEqual((docker.ran, docker.asked, morning.outcome.bumps), ([], [("1", "")], []))

    def test_current_stopped_or_unreadable_is_left_alone(self):
        notices, _unchecked, _fetched, _downloaded = self.check({"PLEX_VERSION": TAG}, morning=self.morning())
        self.assertEqual(notices, [])
        for version in ("", "unknown"):
            with self.subTest(version=version):
                notices, unchecked, fetched, _downloaded = self.check({"PLEX_VERSION": version})
                fetched.assert_not_called()
                self.assertEqual((notices, unchecked), ([], []))

    def test_a_feed_that_fails_or_offers_nothing_is_unchecked(self):
        _notices, unchecked, _fetched, _downloaded = self.check(error=OSError("feed down"))
        self.assertEqual(unchecked, [("plex", "feed down")])
        _notices, unchecked, _fetched, _downloaded = self.check(found=None)
        self.assertEqual(unchecked, [("plex", "the Plex feed names no QNAP package for this NAS")])

    def test_an_installer_that_moves_plex_is_an_issue(self):
        moved = "updates: moved /volume2/apps/PlexMediaServer to /volume1/apps/PlexMediaServer\nupdates: version 1.43.7\n"
        morning = self.morning(HostDocker(moved, statuses=(IDLE, status())))
        self.check(morning=morning)
        [issue] = morning.outcome.issues
        self.assertIn("The installer moved Plex: /volume2/apps/PlexMediaServer, now /volume1/apps/PlexMediaServer. "
                      "Put it back in App Center.", issue.detail)
        self.assertEqual((morning.outcome.bumps, morning.outcome.rejected), ([], [("plex", "1.43.7.11300")]))

    def test_no_install_folder_stops_nothing(self):
        docker = HostDocker("updates: nowhere\n", 5)
        morning = self.morning(docker)
        self.check(morning=morning)
        self.assertIn("QTS lists no install folder with plex.sh, so Plex was not stopped", morning.outcome.issues[0].detail)
        self.assertEqual(len(docker.asked), 1)

    def test_both_installers_leave_the_container_cgroups_first_and_install_in_place(self):
        for script, stop in ((jobs.PLEX_INSTALL, 'plex.sh" stop'), (jobs.TAILSCALE_INSTALL, 'Tailscale.sh" stop')):
            with self.subTest(stop=stop):
                self.assertTrue(script.startswith(jobs.LEAVE_CONTAINER))
                self.assertLess(script.index("updates: nowhere"), script.index(stop))
                self.assertLess(script.index(stop), script.index("export QINSTALL_PATH"))
                self.assertLess(script.index("export QINSTALL_PATH"), script.index('sh "$1"'))
                self.assertIn("updates: moved", script)
        self.assertLess(jobs.PLEX_INSTALL.index("updates: busy"), jobs.PLEX_INSTALL.index('plex.sh" stop'))
