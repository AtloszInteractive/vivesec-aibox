"""R-K5, R-A2: the "Search in" choice kept per user on the box. A preference,
never a grant: only drives the caller is granted are kept or offered back."""
import os
import tempfile
import unittest
from unittest.mock import patch

import drive_choice
from store_http_test import OTHER, ROOM, StandaloneHttpCase

THIRD = "/storage/drives/third"


class CleanTest(unittest.TestCase):
    def test_what_a_choice_may_be(self):
        self.assertEqual(drive_choice.clean_scope({"mode": "all", "drives": [ROOM]}),
                         {"mode": "all", "drives": []})
        self.assertEqual(drive_choice.clean_scope({"mode": "pick",
                                                   "drives": [ROOM + "/", ROOM, OTHER]}),
                         {"mode": "pick", "drives": [ROOM, OTHER]})
        for bad in (None, {"mode": "every"}, {"mode": "pick", "drives": []},
                    {"mode": "pick", "drives": [ROOM + "/sub"]},
                    {"mode": "pick", "drives": ["/storage/drives/.."]},
                    {"mode": "pick", "drives": ["/etc"]},
                    {"mode": "pick", "drives": "x"},
                    {"mode": "pick", "drives": [ROOM] * 65}):
            with self.assertRaises(ValueError, msg=bad):
                drive_choice.clean_scope(bad)

    def test_only_granted_drives_come_back(self):
        pick = {"mode": "pick", "drives": [ROOM, OTHER]}
        self.assertEqual(drive_choice.visible(pick, [OTHER, THIRD]),
                         {"mode": "pick", "drives": [OTHER]})
        self.assertIsNone(drive_choice.visible(pick, [THIRD]))
        self.assertIsNone(drive_choice.visible(None, [ROOM]))
        self.assertEqual(drive_choice.visible({"mode": "all", "drives": []}, []),
                         {"mode": "all", "drives": []})

    def test_kept_across_restarts_per_user(self):
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "drive-choice", "scope.json")
            store = drive_choice.ScopeChoices(path)
            store.set("vvs:anna", {"mode": "pick", "drives": [ROOM]})
            store.set("local:anna", {"mode": "all", "drives": []})
            again = drive_choice.ScopeChoices(path)
            self.assertEqual(again.get("vvs:anna"), {"mode": "pick", "drives": [ROOM]})
            self.assertEqual(again.get("local:anna"), {"mode": "all", "drives": []})
            again.set("vvs:anna", None)
            self.assertIsNone(drive_choice.ScopeChoices(path).get("vvs:anna"))
            again.purge()
            self.assertFalse(os.path.exists(path))


class ScopeHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        patcher = patch.object(self.service, "SCOPE_CHOICES", drive_choice.ScopeChoices(
            os.path.join(self.dir.name, "scope.json")))
        patcher.start()
        self.addCleanup(patcher.stop)

    def scope(self, drives=(ROOM + "/", OTHER + "/"), user="anna"):
        status, body = self.call("GET", "/api/v1/ui/scope", drives=drives, user=user)
        self.assertEqual(status, 200, body)
        return body["search"]

    def choose(self, choice, drives=(ROOM + "/", OTHER + "/"), user="anna"):
        return self.call("POST", "/api/v1/ui/scope/search", choice, drives=drives, user=user)

    def test_the_choice_follows_the_user_and_never_widens_the_scope(self):
        self.assertIsNone(self.scope())
        status, body = self.choose({"mode": "pick", "drives": [OTHER]})
        self.assertEqual((status, body["search"]), (200, {"mode": "pick", "drives": [OTHER]}))
        self.assertEqual(self.scope(), {"mode": "pick", "drives": [OTHER]})
        self.assertIsNone(self.scope(user="bob"))
        # A drive the caller is not granted is refused, and nothing changes.
        status, body = self.choose({"mode": "pick", "drives": [OTHER, THIRD]})
        self.assertEqual(status, 403, body)
        self.assertEqual(self.scope(), {"mode": "pick", "drives": [OTHER]})
        # The grant is gone: the stored pick is not offered back.
        self.assertIsNone(self.scope(drives=(ROOM + "/",)))
        status, body = self.choose({"mode": "pick", "drives": [ROOM + "/sub"]})
        self.assertEqual((status, body["error"]), (400, "invalid_scope"))
        self.assertEqual(self.choose({"mode": "all"})[1]["search"], {"mode": "all", "drives": []})
        self.assertEqual(self.scope(), {"mode": "all", "drives": []})
        self.assertIsNone(self.choose({"mode": "active"})[1]["search"])
        self.assertIsNone(self.scope())

    def test_a_request_still_checks_its_own_drives(self):
        self.choose({"mode": "all"})
        status, _ = self.call("POST", "/api/v1/ui/files/children", {"path": THIRD},
                              drives=(ROOM + "/",))
        self.assertEqual(status, 403)

    def test_the_scope_names_the_exclusion_markers(self):
        # AC9: the file panel marks what the search leaves out.
        with patch.object(self.service.source_exclude, "MARKERS", ("_kizart",)):
            status, body = self.call("GET", "/api/v1/ui/scope", drives=(ROOM + "/",))
        self.assertEqual((status, body["exclude_markers"]), (200, ["_kizart"]))


if __name__ == "__main__":
    unittest.main()
