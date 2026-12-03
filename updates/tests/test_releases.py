"""QTS Live Update, and Tailscale's stable QNAP packages."""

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
from updater.mail import Bump, Notice, pinned_letter
from updater.releases import Firmware, Package, download, names_build, qts_firmware, tailscale_package, tailscale_stable
from updater.runtime import DockerError
from tests.support import (
    APPS,
    CONFIG,
)


QTS_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<docRoot><storage>
  <model>
    <productName>TS-1264U-RP,TS-464U</productName>
    <modelName>TS-X64U</modelName>
    <firmware><version>5.2.12</version><number>3700</number><buildNumber>20261201</buildNumber></firmware>
  </model>
  <model>
    <productName>TS-264,TS-464,TS-664</productName>
    <modelName>TS-X64</modelName>
    <firmware>
      <version>5.2.11</version><number>3683</number><buildNumber>20261114</buildNumber>
      <updateInfoURL>https://static.myqnapcloud.com/qts_release_note/5.2.11.3683/qts_note.html</updateInfoURL>
    </firmware>
  </model>
</storage></docRoot>
"""


class QtsTests(unittest.TestCase):
    APP = APPS["qts"]
    RUNNING = {
        "QTS_VERSION": "5.2.11", "QTS_NUMBER": "3683", "QTS_BUILD": "20261114",
        "QTS_MODEL": "TS-X64", "QTS_FEED": "https://update.qnap.com/QTS_FW_5.2.0.xml",
    }

    def check(self, env: dict[str, str], found=None, error: Exception | None = None):
        notices: list[Notice] = []
        unchecked: list[tuple[str, str]] = []
        public = mock.patch.object(jobs, "qts_public", side_effect=error, return_value=found)
        with mock.patch.dict(os.environ, env), public as fetched:
            jobs._qts(self.APP, notices, unchecked)
        return notices, unchecked, fetched

    def test_the_feed_entry_for_the_model_is_read(self):
        found = qts_firmware(QTS_FEED, "TS-X64")
        self.assertEqual(found, Firmware("5.2.11", "3683", "20261114", "https://static.myqnapcloud.com/qts_release_note/5.2.11.3683/qts_note.html"))
        self.assertEqual(found.label, "5.2.11.3683 build 20261114")
        self.assertEqual(qts_firmware(QTS_FEED, "TS-464U").version, "5.2.12")
        self.assertIsNone(qts_firmware(QTS_FEED, "TS-X53"))

    def test_the_running_build_is_current(self):
        notices, unchecked, _fetched = self.check(self.RUNNING, qts_firmware(QTS_FEED, "TS-X64"))
        self.assertEqual((notices, unchecked), ([], []))

    def test_a_newer_firmware_is_a_notice(self):
        found = Firmware("5.2.12", "3700", "20261201", "https://example.test/notes")
        notices, _unchecked, fetched = self.check(self.RUNNING, found)
        fetched.assert_called_once_with("https://update.qnap.com/QTS_FW_5.2.0.xml", "TS-X64")
        self.assertEqual(notices, [Notice("qts", "5.2.11.3683 build 20261114", "5.2.12.3700 build 20261201", "https://example.test/notes")])

    def test_a_rebuild_of_the_same_version_counts(self):
        notices, _unchecked, _fetched = self.check(self.RUNNING, Firmware("5.2.11", "3683", "20261120"))
        self.assertEqual(notices, [Notice("qts", "5.2.11.3683 build 20261114", "5.2.11.3683 build 20261120", jobs.QTS_DOWNLOADS)])

    def test_an_older_feed_is_not_a_notice(self):
        notices, _unchecked, _fetched = self.check(self.RUNNING, Firmware("5.2.10", "3650", "20261001"))
        self.assertEqual(notices, [])

    def test_off_a_qnap_nothing_is_fetched(self):
        notices, unchecked, fetched = self.check({"QTS_VERSION": ""})
        fetched.assert_not_called()
        self.assertEqual((notices, unchecked), ([], []))
        _notices, _unchecked, fetched = self.check({**self.RUNNING, "QTS_FEED": ""})
        fetched.assert_not_called()

    def test_a_failed_check_or_a_missing_model_is_unchecked(self):
        _notices, unchecked, _fetched = self.check(self.RUNNING, error=OSError("feed down"))
        self.assertEqual(unchecked, [("qts", "feed down")])
        _notices, unchecked, _fetched = self.check(self.RUNNING, None)
        self.assertEqual(unchecked, [("qts", "no firmware for TS-X64")])

    def test_the_mail_row_has_the_title_and_both_builds(self):
        letter = pinned_letter([Notice("qts", "5.2.11.3683 build 20261114", "5.2.12.3700 build 20261201", "https://example.test/notes")])
        self.assertIn("QTS", letter.html)
        self.assertIn("5.2.12.3700 build 20261201", letter.text)
        self.assertIn('src="https://raw.githubusercontent.com/helderjgoncalves/Homelab-Infrastructure/main/updates/icons/qts.png"', letter.html)


# The stable feed as pkgs.tailscale.com/stable/?mode=json returns it, trimmed to the QNAP keys.
TAILSCALE_FEED = {
    "QPKGs": {
        "arm-x19": "Tailscale_1.106.3_arm-x19.qpkg", "arm-x31": "Tailscale_1.106.3_arm-x31.qpkg",
        "arm-x41": "Tailscale_1.106.3_arm-x41.qpkg", "arm_64": "Tailscale_1.106.3_arm_64.qpkg",
        "x86": "Tailscale_1.106.3_x86.qpkg", "x86_64": "Tailscale_1.106.3_x86_64.qpkg",
        "x86_ce53xx": "Tailscale_1.106.3_x86_ce53xx.qpkg",
    },
    "QPKGsVersion": "1.106.3",
    "Version": "1.106.3",
}
PACKAGE = Package((1, 106, 3), "1.106.3", "x86_64", "https://pkgs.tailscale.com/stable/Tailscale_1.106.3_x86_64.qpkg")
# The lines of the package's own install script that name its version and CPU.
HEADER = (
    b'#!/bin/sh\n/usr/local/sbin/notify send -A A039 -C C001 -M 51 -l error -t 3 "[{0}] {1} {2} install failed" "App Center" "Tailscale" "1.106.3"\n'
    b'[ $(/usr/bin/expr match "$cpu_arch" "x86_64") -ne 0 ] || return 1\n'
)
INSTALLED = "Install QNAP package on TS-NAS...\nupdates: version 1.106.3\nupdates: enabled FALSE\nupdates: binary 1.106.3\n"


class TailscaleFeedTests(unittest.TestCase):
    def test_the_package_for_this_cpu_is_read(self):
        self.assertEqual(tailscale_package(TAILSCALE_FEED, "x86_64"), PACKAGE)
        self.assertEqual(tailscale_package(TAILSCALE_FEED, "arm_64").url, "https://pkgs.tailscale.com/stable/Tailscale_1.106.3_arm_64.qpkg")
        self.assertEqual(PACKAGE.file, "Tailscale_1.106.3_x86_64.qpkg")

    def test_anything_but_a_stable_package_for_exactly_this_cpu_is_refused(self):
        cases = {
            "odd minor (unstable)": {"QPKGsVersion": "1.107.62", "QPKGs": {"x86_64": "Tailscale_1.107.62_x86_64.qpkg"}},
            "no file for the cpu": {**TAILSCALE_FEED, "QPKGs": {"x86": "Tailscale_1.106.3_x86.qpkg"}},
            "another cpu's file": {**TAILSCALE_FEED, "QPKGs": {"x86_64": "Tailscale_1.106.3_x86.qpkg"}},
            "another version's file": {**TAILSCALE_FEED, "QPKGs": {"x86_64": "Tailscale_1.104.7_x86_64.qpkg"}},
            "no version": {"QPKGs": TAILSCALE_FEED["QPKGs"]},
            "a beta": {"QPKGsVersion": "1.106.0-pre", "QPKGs": {"x86_64": "Tailscale_1.106.0-pre_x86_64.qpkg"}},
        }
        for name, payload in cases.items():
            with self.subTest(name):
                self.assertIsNone(tailscale_package(payload, "x86_64"))

    def test_an_unknown_cpu_is_never_guessed(self):
        with mock.patch.object(releases, "_get_json") as fetched:
            for machine in ("armv7l", "i686", ""):
                with self.subTest(machine=machine), self.assertRaises(ValueError):
                    tailscale_stable(machine)
        fetched.assert_not_called()
        with mock.patch.object(releases, "_get_json", return_value=TAILSCALE_FEED) as fetched:
            self.assertEqual(tailscale_stable("x86_64"), PACKAGE)
        fetched.assert_called_once_with("https://pkgs.tailscale.com/stable/?mode=json")

    def test_the_install_script_must_name_this_version_and_cpu(self):
        self.assertTrue(names_build(HEADER, "Tailscale", "1.106.3", "x86_64"))
        self.assertFalse(names_build(HEADER, "Tailscale", "1.106.3", "aarch64"))
        self.assertFalse(names_build(HEADER.replace(b"1.106.3", b"1.104.7"), "Tailscale", "1.106.3", "x86_64"))


class TailscaleDownloadTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.target = self.dir / PACKAGE.file

    def fetch(self, body: bytes, checksum: str):
        urls = []

        def urlopen(request, timeout):
            urls.append(request.full_url)
            return io.BytesIO(checksum.encode() if request.full_url.endswith(".sha256") else body)

        with mock.patch.object(releases.urllib.request, "urlopen", urlopen):
            download(PACKAGE, self.target)
        return urls

    def test_a_package_that_matches_its_checksum_is_kept(self):
        body = HEADER + b"payload"
        urls = self.fetch(body, f"{hashlib.sha256(body).hexdigest()}\n")
        self.assertEqual(urls, [f"{PACKAGE.url}.sha256", PACKAGE.url])
        self.assertEqual(self.target.read_bytes(), body)

    def test_a_package_that_does_not_match_leaves_nothing(self):
        with self.assertRaisesRegex(ValueError, "does not match its SHA-256"):
            self.fetch(b"tampered", hashlib.sha256(b"original").hexdigest())
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_a_checksum_file_that_is_not_one_stops_before_the_download(self):
        with self.assertRaisesRegex(ValueError, "is not a SHA-256"):
            self.fetch(b"payload", "<html>not found</html>")
        self.assertEqual(list(self.dir.iterdir()), [])


def status(state: str = "Running", *active: str) -> str:
    """`tailscale status --json`, trimmed: this NAS, an idle peer, and a live session for each name in `active`."""
    peers = {f"nodekey:{index}": {"HostName": name, "Active": True} for index, name in enumerate(active)}
    peers["nodekey:idle"] = {"HostName": "idle-laptop", "Active": False}
    return json.dumps({"BackendState": state, "Self": {"HostName": "NASHome", "Active": False}, "Peer": peers}, indent=2)


class HostDocker:
    """run_on_host answers the status script with `statuses` in turn, and the installer with `output`."""

    def __init__(self, output: str = INSTALLED, code: int = 0, error: Exception | None = None, statuses: tuple[str, ...] = ()):
        self.output, self.code, self.error = output, code, error
        self.statuses = list(statuses)
        self.ran: list[tuple] = []
        self.asked: list[tuple[str, ...]] = []

    def run_on_host(self, image: str, script: str, *args: str) -> tuple[int, str]:
        if script == jobs.TAILSCALE_STATUS:
            self.asked.append(args)
            return 0, self.statuses.pop(0)
        self.ran.append((image, script, args, Path(args[0]).is_file()))
        if self.error:
            raise self.error
        return self.code, self.output


class TailscaleTests(unittest.TestCase):
    APP = APPS["tailscale"]
    OFF = {"TAILSCALE_VERSION": "1.104.7-1", "TAILSCALE_ENABLED": "FALSE"}
    ON = {"TAILSCALE_VERSION": "1.104.7-1", "TAILSCALE_ENABLED": "TRUE"}
    WAITS = Notice("tailscale", "1.104.7", "1.106.3", jobs.TAILSCALE_CHANGELOG, False, "busy")
    INSTALLED_ON = INSTALLED.replace("enabled FALSE", "enabled TRUE")

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for patcher in (mock.patch.object(jobs, "PACKAGES", self.dir), mock.patch.object(jobs.platform, "machine", return_value="x86_64")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def check(self, env: dict[str, str], found=PACKAGE, morning: Morning | None = None, error: Exception | None = None, header: bytes = HEADER):
        notices: list[Notice] = []
        unchecked: list[tuple[str, str]] = []

        def fetch(package, target):
            target.write_bytes(header + b"payload")

        stable = mock.patch.object(jobs, "tailscale_stable", side_effect=error, return_value=found)
        with mock.patch.dict(os.environ, env), stable as fetched, mock.patch.object(jobs, "download", side_effect=fetch) as downloaded:
            jobs._tailscale(self.APP, notices, unchecked, morning)
        return notices, unchecked, fetched, downloaded

    def morning(self, docker=None, dry: bool = False, rejected=frozenset()) -> Morning:
        return Morning(docker or HostDocker(), CONFIG, dry, Outcome(), rejected)

    def test_a_stable_release_goes_in_while_tailscale_is_off(self):
        docker = HostDocker()
        morning = self.morning(docker)
        notices, _unchecked, fetched, _downloaded = self.check(self.OFF, morning=morning)
        fetched.assert_called_once_with("x86_64")
        self.assertEqual(notices, [])
        self.assertEqual(morning.outcome.bumps, [Bump("tailscale", "1.104.7", "1.106.3", jobs.TAILSCALE_CHANGELOG)])
        self.assertEqual(morning.outcome.issues, [])
        [(image, script, args, present)] = docker.ran
        self.assertEqual((image, script, args, present), (jobs.auto.TOOLS, jobs.TAILSCALE_INSTALL, (str(self.dir / PACKAGE.file), "FALSE"), True))
        self.assertEqual(docker.asked, [])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_while_another_device_is_connected_it_waits_and_nothing_is_touched(self):
        docker = HostDocker(statuses=(status("Running", "iphone", "macbook"),))
        morning = self.morning(docker)
        notices, _unchecked, _fetched, downloaded = self.check(self.ON, morning=morning)
        self.assertEqual(notices, [self.WAITS])
        downloaded.assert_not_called()
        self.assertEqual((docker.ran, docker.asked), ([], [("1",)]))
        self.assertEqual(jobs.connected(json.loads(status("Running", "iphone", "macbook"))), ["iphone", "macbook"])

    def test_with_nobody_connected_it_is_stopped_updated_and_started_again(self):
        docker = HostDocker(self.INSTALLED_ON, statuses=(status("Running"), status("Running")))
        morning = self.morning(docker)
        notices, _unchecked, _fetched, _downloaded = self.check(self.ON, morning=morning)
        self.assertEqual(notices, [])
        self.assertEqual(morning.outcome.bumps, [Bump("tailscale", "1.104.7", "1.106.3", jobs.TAILSCALE_CHANGELOG)])
        self.assertEqual(morning.outcome.issues, [])
        self.assertEqual(docker.ran[0][2][1], "TRUE")
        self.assertEqual(docker.asked, [("1",), (str(jobs.TAILSCALE_BACK),)])

    def test_one_that_does_not_come_back_is_mailed(self):
        for after, said in (("failed to connect to local tailscaled", "not answering"), (status("Starting"), "Starting")):
            with self.subTest(said=said):
                morning = self.morning(HostDocker(self.INSTALLED_ON, statuses=(status("Running"), after)))
                self.check(self.ON, morning=morning)
                self.assertEqual(len(morning.outcome.bumps), 1)
                [issue] = morning.outcome.issues
                self.assertEqual(issue.detail, f"Tailscale did not come back after the install: it was Running and is {said}. Start it in App Center.")

    def test_a_failed_install_while_running_still_checks_it_came_back(self):
        old = "Installation Abort.\nupdates: version 1.104.7-1\nupdates: enabled TRUE\nupdates: binary 1.104.7\n"
        docker = HostDocker(old, statuses=(status("Running"), status("Running")))
        morning = self.morning(docker)
        self.check(self.ON, morning=morning)
        [issue] = morning.outcome.issues
        self.assertIn("QTS lists 1.104.7 and the binary says 1.104.7", issue.detail)
        self.assertEqual((morning.outcome.bumps, morning.outcome.rejected), ([], [("tailscale", "1.106.3")]))
        self.assertEqual(len(docker.asked), 2)

    def test_an_enabled_tailscale_that_does_not_answer_is_unchecked(self):
        docker = HostDocker(statuses=("failed to connect to local tailscaled",))
        notices, unchecked, _fetched, downloaded = self.check(self.ON, morning=self.morning(docker))
        self.assertEqual((notices, unchecked), ([], [("tailscale", "Tailscale is enabled, but tailscaled did not answer")]))
        downloaded.assert_not_called()

    def test_a_new_major_is_installed_by_hand(self):
        major = Package((2, 0, 0), "2.0.0", "x86_64", "https://pkgs.tailscale.com/stable/Tailscale_2.0.0_x86_64.qpkg")
        notices, _unchecked, _fetched, downloaded = self.check(self.ON, major, self.morning())
        self.assertEqual(notices, [Notice("tailscale", "1.104.7", "2.0.0", jobs.TAILSCALE_CHANGELOG)])
        downloaded.assert_not_called()

    def test_the_sunday_mail_and_a_dry_run_change_nothing(self):
        notices, _unchecked, _fetched, downloaded = self.check(self.ON)
        self.assertEqual(notices, [Notice("tailscale", "1.104.7", "1.106.3", jobs.TAILSCALE_CHANGELOG, False, "auto")])
        docker = HostDocker(statuses=(status("Running"),))
        morning = self.morning(docker, dry=True)
        _notices, _unchecked, _fetched, dry_downloaded = self.check(self.ON, morning=morning)
        for fetch in (downloaded, dry_downloaded):
            fetch.assert_not_called()
        self.assertEqual((docker.ran, docker.asked, morning.outcome.bumps), ([], [("1",)], []))

    def test_current_missing_or_unreadable_is_left_alone(self):
        notices, _unchecked, _fetched, _downloaded = self.check({**self.OFF, "TAILSCALE_VERSION": "1.106.3"}, morning=self.morning())
        self.assertEqual(notices, [])
        for version in ("", "unknown"):
            with self.subTest(version=version):
                notices, unchecked, fetched, _downloaded = self.check({**self.OFF, "TAILSCALE_VERSION": version})
                fetched.assert_not_called()
                self.assertEqual((notices, unchecked), ([], []))

    def test_a_feed_that_fails_or_offers_nothing_is_unchecked(self):
        _notices, unchecked, _fetched, _downloaded = self.check(self.OFF, error=OSError("feed down"))
        self.assertEqual(unchecked, [("tailscale", "feed down")])
        _notices, unchecked, _fetched, _downloaded = self.check(self.OFF, None)
        self.assertEqual(unchecked, [("tailscale", "the stable feed names no stable package for this NAS")])

    def test_a_package_for_another_build_is_never_run(self):
        docker = HostDocker()
        morning = self.morning(docker)
        self.check(self.OFF, morning=morning, header=HEADER.replace(b'"x86_64"', b'"aarch64"'))
        self.assertEqual(docker.ran, [])
        self.assertIn("does not say it is Tailscale 1.106.3 for a x86_64 CPU", morning.outcome.issues[0].detail)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_an_install_that_leaves_the_old_version_is_an_issue_and_not_tried_again(self):
        docker = HostDocker("Installation Abort.\nupdates: version 1.104.7-1\nupdates: enabled FALSE\nupdates: binary 1.104.7\n")
        morning = self.morning(docker)
        self.check(self.OFF, morning=morning)
        [issue] = morning.outcome.issues
        self.assertIn("QTS lists 1.104.7 and the binary says 1.104.7", issue.detail)
        self.assertIn("Installation Abort.", issue.detail)
        self.assertIn(PACKAGE.url, issue.detail)
        self.assertEqual((morning.outcome.bumps, morning.outcome.rejected), ([], [("tailscale", "1.106.3")]))
        again = self.morning(rejected={("tailscale", "1.106.3")})
        notices, _unchecked, _fetched, downloaded = self.check(self.OFF, morning=again)
        downloaded.assert_not_called()
        self.assertEqual(notices, [Notice("tailscale", "1.104.7", "1.106.3", jobs.TAILSCALE_CHANGELOG)])

    def test_turned_on_or_off_meanwhile_it_is_tried_the_next_morning(self):
        morning = self.morning(HostDocker("updates: changed\n", 3))
        notices, _unchecked, _fetched, _downloaded = self.check(self.OFF, morning=morning)
        self.assertEqual((notices, morning.outcome.issues, morning.outcome.rejected, morning.outcome.bumps), ([], [], [], []))

    def test_a_script_that_cannot_leave_the_container_cgroups_stops_nothing(self):
        docker = HostDocker("updates: cgroup\n", 4, statuses=(status("Running"),))
        morning = self.morning(docker)
        self.check(self.ON, morning=morning)
        self.assertIn("could not leave the one-shot container's cgroups, so Tailscale was not stopped", morning.outcome.issues[0].detail)
        self.assertEqual(len(docker.asked), 1)

    def test_an_installer_that_moves_tailscale_is_an_issue(self):
        moved = "updates: moved /volume2/apps/Tailscale to /volume1/apps/Tailscale\n" + INSTALLED
        morning = self.morning(HostDocker(moved))
        self.check(self.OFF, morning=morning)
        [issue] = morning.outcome.issues
        self.assertIn("The installer moved Tailscale: /volume2/apps/Tailscale, now /volume1/apps/Tailscale.", issue.detail)
        self.assertEqual((morning.outcome.bumps, morning.outcome.rejected), ([], [("tailscale", "1.106.3")]))

    def test_no_install_folder_stops_nothing(self):
        docker = HostDocker("updates: nowhere\n", 5, statuses=(status("Running"),))
        morning = self.morning(docker)
        self.check(self.ON, morning=morning)
        self.assertIn("QTS lists no install folder with Tailscale.sh, so Tailscale was not stopped", morning.outcome.issues[0].detail)
        self.assertEqual(len(docker.asked), 1)

    def test_an_installer_that_cannot_start_is_an_issue(self):
        morning = self.morning(HostDocker(error=DockerError("permission denied")))
        self.check(self.OFF, morning=morning)
        self.assertIn("The installer could not be started: permission denied.", morning.outcome.issues[0].detail)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_the_waiting_row_says_when_it_goes_in(self):
        self.assertEqual(self.WAITS.detail, "Goes in by itself the first morning nobody is using it.")
        letter = pinned_letter([self.WAITS])
        self.assertIn("Tailscale", letter.html)
        self.assertIn('icons/tailscale.png"', letter.html)
