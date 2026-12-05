"""The box probe: a drive is granted only when the ViVeSecBox hands over a file
from it in the user's name, and the answer is remembered for a short time."""
import base64
import unittest

import drive_probe
import scope

FINANCE, LEGAL, HR = ("/storage/drives/finance", "/storage/drives/legal",
                      "/storage/drives/hr")


class FakeBox:
    def __init__(self, reachable, down=False):
        self.reachable = reachable  # user -> set of drive roots
        self.down = down
        self.calls = []

    def fetch(self, user, path):
        self.calls.append((user, path))
        if self.down:
            raise drive_probe.ChannelDown("no ws-fs channel connected")
        root = path.rsplit("/", 1)[0]
        if root in self.reachable.get(user, ()):
            return {"type": "get-file", "ack": 1}
        return {"type": "get-file", "ack": 1, "error": "request"}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def candidates(roots=(FINANCE, LEGAL)):
    return lambda: {root: [root + "/a.txt"] for root in roots}


class DriveProbeTest(unittest.TestCase):
    def test_only_a_handed_over_file_grants_its_drive(self):
        box = FakeBox({"anna": {FINANCE}})
        probe = drive_probe.DriveProbe(box.fetch, candidates())
        self.assertEqual(probe.drives_for("anna"), [FINANCE])
        self.assertEqual(probe.drives_for("bob"), [])
        self.assertEqual(probe.drives_for(""), [])

    def test_the_answer_is_remembered_until_it_expires(self):
        box, clock = FakeBox({"anna": {FINANCE}}), Clock()
        probe = drive_probe.DriveProbe(box.fetch, candidates(), ttl=900, clock=clock)
        probe.drives_for("anna")
        probe.drives_for("anna")
        self.assertEqual(len(box.calls), 2)
        box.reachable["anna"] = {FINANCE, LEGAL}
        clock.now += 899
        self.assertEqual(probe.drives_for("anna"), [FINANCE])
        clock.now += 2
        self.assertEqual(probe.drives_for("anna"), [FINANCE, LEGAL])

    def test_a_new_synced_drive_is_asked_at_once(self):
        box = FakeBox({"anna": {FINANCE, HR}})
        roots = [FINANCE, LEGAL]
        probe = drive_probe.DriveProbe(
            box.fetch, lambda: {root: [root + "/a.txt"] for root in roots})
        self.assertEqual(probe.drives_for("anna"), [FINANCE])
        roots.append(HR)
        self.assertEqual(probe.drives_for("anna"), [FINANCE, HR])

    def test_a_lost_channel_grants_nothing_and_is_not_remembered(self):
        box = FakeBox({"anna": {FINANCE}}, down=True)
        probe = drive_probe.DriveProbe(box.fetch, candidates())
        self.assertEqual(probe.drives_for("anna"), [])
        box.down = False
        self.assertEqual(probe.drives_for("anna"), [FINANCE])

    def test_later_files_are_tried_when_one_fails(self):
        replies = iter([{"error": "internal"}, {}])
        probe = drive_probe.DriveProbe(
            lambda _user, _path: next(replies),
            lambda: {FINANCE: [FINANCE + "/gone.txt", FINANCE + "/b.txt"]})
        self.assertEqual(probe.drives_for("anna"), [FINANCE])

    def test_zero_ttl_asks_every_time(self):
        box = FakeBox({"anna": {FINANCE}})
        probe = drive_probe.DriveProbe(box.fetch, candidates((FINANCE,)), ttl=0)
        probe.drives_for("anna")
        probe.drives_for("anna")
        self.assertEqual(len(box.calls), 2)

    def test_a_scheduled_run_asks_fresh_and_tells_a_lost_channel(self):
        # F2: a removed right is not granted from the cache, a down box is not "no right"
        box = FakeBox({"anna": {FINANCE, LEGAL}})
        probe = drive_probe.DriveProbe(box.fetch, candidates(), ttl=900, clock=Clock())
        self.assertEqual(probe.drives_for("anna"), [FINANCE, LEGAL])
        box.reachable["anna"] = {FINANCE}
        self.assertEqual(probe.drives_for("anna"), [FINANCE, LEGAL])
        self.assertEqual(probe.drives_for("anna", fresh=True), [FINANCE])
        box.down = True
        with self.assertRaises(drive_probe.ChannelDown):
            probe.drives_for("anna", fresh=True, strict=True)
        self.assertEqual(probe.drives_for("anna", fresh=True), [])

    def test_probe_files_picks_small_files_of_each_drive(self):
        files = [{"path": FINANCE + "/big.pdf", "size": drive_probe.MAX_PROBE_BYTES + 1},
                 {"path": FINANCE + "/empty.txt", "size": 0},
                 {"path": FINANCE + "/b.txt", "size": 20},
                 {"path": FINANCE + "/sub/a.txt", "size": 10},
                 {"path": FINANCE + "x/other.txt", "size": 1},
                 {"path": LEGAL + "/huge.zip", "size": drive_probe.MAX_PROBE_BYTES + 1}]
        self.assertEqual(drive_probe.probe_files(files, [FINANCE, LEGAL, HR]),
                         {FINANCE: [FINANCE + "/sub/a.txt", FINANCE + "/b.txt"]})

    def test_parse_ttl(self):
        self.assertEqual(drive_probe.parse_ttl("60"), 60.0)
        self.assertEqual(drive_probe.parse_ttl("-5"), 0.0)
        self.assertEqual(drive_probe.parse_ttl("99999"), drive_probe.MAX_TTL)
        for raw in ("", "soon", None, "nan"):
            self.assertEqual(drive_probe.parse_ttl(raw), drive_probe.DEFAULT_TTL)


class ScopePriorityTest(unittest.TestCase):
    def test_the_probe_comes_after_the_header_and_the_entitlements(self):
        probed = lambda _user: [LEGAL]  # noqa: E731
        roots, source = scope.granted_drives(user="anna", box_probe=probed)
        self.assertEqual((roots, source), ([LEGAL], scope.SOURCE_BOX_PROBE))
        header = base64.urlsafe_b64encode(FINANCE.encode("utf-8")).decode("ascii")
        roots, source = scope.granted_drives(other_drives_header=header,
                                             user="anna", box_probe=probed)
        self.assertEqual((roots, source), ([FINANCE], scope.SOURCE_HEADER))

    def test_a_signed_assertion_is_not_widened_by_the_probe(self):
        roots, source = scope.granted_drives(
            user="anna", asserted_drives=[],
            box_probe=lambda _user: self.fail("probe must not run"))
        self.assertEqual((roots, source), ([], None))

    def test_the_probe_never_grants_a_local_room(self):
        roots, _source = scope.granted_drives(
            user="anna", box_probe=lambda _user: ["/storage/local/Teszt szoba"])
        self.assertEqual(roots, [])


if __name__ == "__main__":
    unittest.main()
