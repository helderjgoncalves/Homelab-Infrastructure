"""The Updates box in Homer: what waits for a hand, and what was updated in the last week."""

from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

from updater import board
from updater import main as update
from updater.mail import Bump, Notice
from updater.runtime import DockerError
from updater.verdict import HELD_AI
from tests.support import CONFIG, MainCase, StateTests

TODAY = date(2026, 12, 9)
OPENCLOUD = Notice("opencloud-opencloud-1", "9.2.0", "v9.3.0", "https://example.test/o")
HA = Notice("homeassistant", "2026.11.4", "2026.12.1", "https://example.test/h", verdict="manual",
            reasons=("The utility_meter <state> changes.",), held=HELD_AI)


class Installs:
    """Each container's image id and version label; a missing one can't be read."""

    def __init__(self, images: dict[str, str], versions: dict[str, str] | None = None):
        self.images = images
        self.versions = versions or {}

    def inspect(self, name: str):
        if name not in self.images:
            raise DockerError(f"{name} not found")
        return SimpleNamespace(name=name, image_id=self.images[name], version=self.versions.get(name, ""))


class BoxTests(StateTests):
    def setUp(self):
        super().setUp()
        board.BOARD.parent.mkdir(parents=True)
        self.docker = Installs({"opencloud-opencloud-1": "sha256:a", "homeassistant": "sha256:h"})

    def update(self, notices=(), bumps=(), today=TODAY):
        board.update(self.docker, CONFIG, list(notices), list(bumps), today)
        return json.loads(board.BOARD.read_text())

    def test_nothing_to_show_hides_the_box(self):
        self.assertEqual(self.update(), {"title": "", "content": ""})

    def test_a_release_to_install_by_hand_comes_first_with_its_link_and_why(self):
        box = self.update([HA, OPENCLOUD], [Bump("traefik", "v3.7.18", "v3.7.19", "https://example.test/t")])
        self.assertEqual(box["title"], "")
        content = box["content"]
        self.assertTrue(content.startswith('<details class="updates-box has-pending"><summary>'))
        self.assertIn('<span class="updates-pending">2 updates to install by hand</span><span class="updates-dot">·</span>'
                      "1 updated in the last 7 days</summary>", content)
        self.assertLess(content.index("To install by hand"), content.index("Updated in the last 7 days"))
        self.assertLess(content.index("Home Assistant"), content.index("OpenCloud"))
        self.assertIn('2026.11.4 → <a href="https://example.test/h" target="_blank" rel="noreferrer">2026.12.1</a>', content)
        self.assertIn("The utility_meter &lt;state&gt; changes.", content)
        self.assertIn('<span class="updates-tag tone-warn">Breaking · AI</span>', content)
        self.assertIn("Today", content)

    def test_what_goes_in_by_itself_or_is_not_decided_is_not_listed(self):
        waiting = [
            Notice("traefik", "v3.7.19", "v3.8.0", "https://example.test/t", by_hand=False),
            Notice("homer", "v26.11.4", "v26.12.1", "https://example.test/m", verdict="auto"),
            Notice("radarr", "6.0", "7.0", "https://example.test/r", verdict="pending"),
        ]
        self.assertEqual(self.update(waiting), {"title": "", "content": ""})

    def test_updates_stay_a_week_one_line_an_app(self):
        self.update(bumps=[Bump("traefik", "v3.7.17", "v3.7.18", "https://example.test/1")], today=TODAY - timedelta(days=3))
        box = self.update(bumps=[Bump("traefik", "v3.7.18", "v3.7.19", "https://example.test/2", reason="safe")])
        self.assertIn("1 updated in the last 7 days</summary>", box["content"])
        self.assertNotIn("updates-pending", box["content"])
        self.assertTrue(box["content"].startswith('<details class="updates-box"><summary>'))
        self.assertEqual(box["content"].count("<li>"), 1)
        self.assertIn('<a href="https://example.test/2" target="_blank" rel="noreferrer">v3.7.17 → v3.7.19</a>', box["content"])
        self.assertIn('<span class="updates-tag tone-ok">Safe · AI</span>', box["content"])
        self.assertEqual(self.update(today=TODAY + timedelta(days=6))["content"].count("<li>"), 1)
        self.assertEqual(self.update(today=TODAY + timedelta(days=7)), {"title": "", "content": ""})

    def test_newest_update_first(self):
        self.update(bumps=[Bump("traefik", "v3.7.18", "v3.7.19")], today=TODAY - timedelta(days=2))
        content = self.update(bumps=[Bump("homer", "v26.11.4", "v26.12.1")])["content"]
        self.assertLess(content.index("Homer"), content.index("Traefik"))
        self.assertIn((TODAY - timedelta(days=2)).strftime("%a"), content)

    def test_a_release_installed_by_hand_moves_to_the_week(self):
        self.update([OPENCLOUD])
        self.docker.images["opencloud-opencloud-1"] = "sha256:b"
        box = self.update(today=TODAY + timedelta(days=1))
        self.assertNotIn("to install by hand", box["content"])
        self.assertIn("9.2.0 → v9.3.0", box["content"])
        self.assertIn("By hand", box["content"])

    def test_a_release_not_listed_while_the_same_install_runs_stays_a_while(self):
        self.update([OPENCLOUD])
        self.assertIn("OpenCloud", self.update(today=TODAY + timedelta(days=board.STALE_DAYS - 1))["content"])
        self.assertEqual(self.update(today=TODAY + timedelta(days=board.STALE_DAYS)), {"title": "", "content": ""})

    def test_an_install_that_cannot_be_read_is_not_taken_for_a_hand(self):
        self.update([OPENCLOUD])
        del self.docker.images["opencloud-opencloud-1"]
        box = self.update(today=TODAY + timedelta(days=1))
        self.assertIn("1 update to install by hand", box["content"])
        self.assertNotIn("By hand", box["content"])

    def test_a_release_listed_in_another_state_leaves_the_box(self):
        self.update([HA])
        waiting = Notice("homeassistant", "2026.11.4", "2026.12.1", "https://example.test/h", by_hand=False, verdict="wait")
        self.assertEqual(self.update([waiting], today=TODAY + timedelta(days=1)), {"title": "", "content": ""})

    def test_a_release_the_updater_installed_is_not_taken_for_a_hand(self):
        self.update([HA])
        self.docker.images["homeassistant"] = "sha256:new"
        box = self.update(bumps=[Bump("homeassistant", "2026.11.4", "2026.12.1")], today=TODAY + timedelta(days=1))
        self.assertNotIn("By hand", box["content"])
        self.assertEqual(box["content"].count("<li>"), 1)

    def test_a_host_app_is_installed_by_hand_once_its_version_changes(self):
        qts = Notice("qts", "5.2.7.3297", "5.2.8.3350", "https://example.test/q")
        with mock.patch.dict("os.environ", {"QTS_VERSION": "5.2.7", "QTS_BUILD": "20251024"}):
            self.update([qts])
        with mock.patch.dict("os.environ", {"QTS_VERSION": "5.2.8", "QTS_BUILD": "20261201"}):
            box = self.update(today=TODAY + timedelta(days=1))
        self.assertIn("By hand", box["content"])

    def test_an_install_never_listed_that_the_updater_did_not_make_went_in_by_hand(self):
        self.docker.versions["opencloud-opencloud-1"] = "9.2.0"
        self.assertEqual(self.update(), {"title": "", "content": ""})
        self.docker.images["opencloud-opencloud-1"] = "sha256:b"
        self.docker.versions["opencloud-opencloud-1"] = "9.3.0"
        content = self.update(today=TODAY + timedelta(days=1))["content"]
        self.assertIn("OpenCloud", content)
        self.assertIn('<a href="https://github.com/opencloud-eu/opencloud/releases/tag/v9.3.0" target="_blank" rel="noreferrer">'
                      "9.2.0 → 9.3.0</a>", content)
        self.assertIn("By hand", content)
        self.assertEqual(content.count("<li>"), 1)
        self.assertEqual(self.update(today=TODAY + timedelta(days=2))["content"].count("<li>"), 1)

    def test_what_went_in_by_hand_is_returned_once_for_the_mail(self):
        self.docker.versions["opencloud-opencloud-1"] = "9.2.0"
        self.assertEqual(board.update(self.docker, CONFIG, [], [], TODAY), [])
        self.docker.images["opencloud-opencloud-1"] = "sha256:b"
        self.docker.versions["opencloud-opencloud-1"] = "9.3.0"
        found = board.update(self.docker, CONFIG, [], [], TODAY + timedelta(days=1))
        self.assertEqual([(bump.key, bump.before, bump.after, bump.hand) for bump in found], [("opencloud-opencloud-1", "9.2.0", "9.3.0", True)])
        self.assertEqual(board.update(self.docker, CONFIG, [], [], TODAY + timedelta(days=2)), [])

    def test_a_host_app_the_updater_installed_is_not_by_hand_the_next_morning(self):
        with mock.patch.dict("os.environ", {"TAILSCALE_VERSION": "1.106.4"}):
            self.update()
            self.update(bumps=[Bump("tailscale", "1.106.4", "1.106.5")], today=TODAY + timedelta(days=1))
        with mock.patch.dict("os.environ", {"TAILSCALE_VERSION": "1.106.5"}):
            box = self.update(today=TODAY + timedelta(days=2))
        self.assertNotIn("By hand", box["content"])
        self.assertIn("tailscale\t1.106.5\t1.106.5", board.RUNNING.read_text())

    def test_the_first_run_only_records_what_runs(self):
        self.docker.images["opencloud-opencloud-1"] = "sha256:b"
        self.assertEqual(self.update(), {"title": "", "content": ""})
        self.assertIn("opencloud-opencloud-1\tsha256:b\t", board.RUNNING.read_text())

    def test_an_install_the_updater_made_or_one_that_cannot_be_read_is_not_by_hand(self):
        self.update()
        self.docker.images["homeassistant"] = "sha256:new"
        del self.docker.images["opencloud-opencloud-1"]
        box = self.update(bumps=[Bump("homeassistant", "2026.11.4", "2026.12.1")], today=TODAY + timedelta(days=1))
        self.assertNotIn("By hand", box["content"])
        self.assertIn("opencloud-opencloud-1\tsha256:a\t", board.RUNNING.read_text())

    def test_a_long_reason_is_cut_at_a_word(self):
        long = Notice("homeassistant", "2026.11.4", "2026.12.1", "https://example.test/h", verdict="manual",
                      reasons=("word " * 100,))
        content = self.update([long])["content"]
        self.assertIn("word…</div>", content)

    def test_only_web_links(self):
        notice = Notice("opencloud-opencloud-1", "9.2.0", "v9.3.0", "javascript:alert(1)")
        self.assertNotIn("<a ", self.update([notice])["content"])

    def test_no_homer_folder_writes_nothing(self):
        board.BOARD.parent.rmdir()
        board.update(self.docker, CONFIG, [OPENCLOUD], [], TODAY)
        self.assertFalse(board.BOARD.exists())
        self.assertFalse(board.PENDING.exists())


class RunTests(MainCase):
    def setUp(self):
        super().setUp()
        board.BOARD.parent.mkdir(parents=True)
        self.docker.inspect = mock.Mock(side_effect=DockerError("not found"))

    def test_the_morning_run_writes_the_box(self):
        self.outcome.bumps.append(Bump("traefik", "v3.7.18", "v3.7.19"))
        self.outcome.notices.append(OPENCLOUD)
        update.main([])
        box = json.loads(board.BOARD.read_text())
        self.assertIn("1 update to install by hand", box["content"])
        self.assertIn("Traefik", box["content"])

    def test_a_dry_run_writes_nothing(self):
        update.main(["--dry-run"])
        self.assertFalse(board.BOARD.exists())

    def test_the_sunday_mail_lists_what_went_in_by_hand(self):
        hand = Bump("opencloud-opencloud-1", "9.2.0", "9.3.0", "https://example.test/o", hand=True)
        with mock.patch.object(board, "update", return_value=[hand]):
            update.main([])
        self.assertEqual([(kept.key, kept.hand) for kept in update._load_bumps()], [("opencloud-opencloud-1", True)])
        with mock.patch.dict("os.environ", {"UPDATE_TODAY": "2026-11-15", "UPDATE_WDAY": "7"}), \
                mock.patch.object(board, "update", return_value=[]):
            update.main(["--digest"])
        letter = self.letters[-1]
        self.assertIn("OpenCloud  9.2.0 → 9.3.0\n  Installed by hand.", letter.text)
        self.assertIn("By hand", letter.html)

    def test_a_box_that_cannot_be_written_does_not_stop_the_run(self):
        with mock.patch.object(board, "update", side_effect=OSError("read-only")):
            self.assertEqual(update.main([]), 0)
