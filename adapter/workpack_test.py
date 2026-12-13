import base64
import csv
import io
import os
import shutil
import tempfile
import unittest

import drivestore
import scope
import workpack
from meta import MetaMirror
from tablestore import TableStore
from workpack import (ChannelSource, ExtractFailed, LocalSource, Limits, StoreSource,
                      WorkPackError)

ALPHA = "/storage/drives/alpha"
BETA = "/storage/drives/beta"


def fake_extract(calls=None):
    """CSV -> one table, TXT -> text, `scan.pdf` -> no text layer, `bad.*` -> 422."""
    def extract(path, content, max_rows):
        if calls is not None:
            calls.append((path, max_rows))
        name = path.rsplit("/", 1)[-1]
        if name.startswith("bad"):
            raise ExtractFailed(422, "the file is damaged")
        if name.endswith(".pdf"):
            return {"text": "", "tables": [], "truncated": False,
                    "warnings": [{"code": "no_text_layer"}, {"code": "text_only"}]}
        if name.endswith(".csv"):
            rows = list(csv.reader(io.StringIO(content.decode("utf-8"))))
            data = rows[1:]
            kept = data[:max_rows]
            warnings = [] if len(kept) == len(data) else [
                {"code": "rows_truncated", "table": name, "rows_total": len(data),
                 "rows_kept": len(kept)}]
            return {"text": "", "truncated": bool(warnings), "warnings": warnings, "tables": [{
                "name": name[:-4], "header": rows[0], "rows": kept,
                "row_numbers": list(range(2, 2 + len(kept))),
                "source": {"file": name, "format": "csv", "columns": ["A", "B"],
                           "percent_columns": ["B"], "notes": ["Price list 2026"]}}]}
        return {"text": content.decode("utf-8"), "tables": [], "truncated": False,
                "warnings": []}
    return extract


class LocalTreeTest(unittest.TestCase):
    """One local folder holds two drives: alpha (in scope) and beta (not)."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.write("alpha/task/prices.csv", "item,discount\nA-1,0.25\nA-2,0.1\nA-3,0.05\nA-4,0\n")
        self.write("alpha/task/notes.txt", "Reference date: 2026-10-31. " * 30)
        self.write("alpha/task/sub/old.csv", "item,discount\nB-1,0.5\n")
        self.write("alpha/task/.hidden.csv", "item,discount\nX,1\n")
        self.write("alpha/task/~$prices.csv", "lock")
        self.write("alpha/task/AI eredmények/report.csv", "item,discount\nR,1\n")
        self.write("alpha/task/photo.png", "png" * 1000)
        self.write("alpha/task/scan.pdf", "scan")
        self.write("alpha/other/secret.txt", "not part of the task")
        self.write("beta/task/foreign.csv", "item,discount\nZ,9\n")
        self.source = LocalSource(self.root, "/storage/drives")
        self.scope = scope.resolve(ALPHA + "/")

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def build(self, items, **kwargs):
        kwargs.setdefault("extract", fake_extract())
        kwargs.setdefault("result_folder", "AI eredmények")
        return workpack.build(self.source, items, self.scope, **kwargs)

    def test_folder_inventory_skips_hidden_lock_and_result_files(self):
        pack = self.build([ALPHA + "/task"])
        self.assertEqual([f.path for f in pack.files], [
            ALPHA + "/task/notes.txt", ALPHA + "/task/photo.png", ALPHA + "/task/prices.csv",
            ALPHA + "/task/scan.pdf", ALPHA + "/task/sub/old.csv"])
        self.assertEqual(pack.skipped, [
            {"path": ALPHA + "/task/.hidden.csv", "reason": "hidden"},
            {"path": ALPHA + "/task/AI eredmények/report.csv", "reason": "result_folder"},
            {"path": ALPHA + "/task/~$prices.csv", "reason": "hidden"}])
        states = {f.path.rsplit("/", 1)[-1]: (f.status, f.reason) for f in pack.files}
        self.assertEqual(states["photo.png"], ("unreadable", "unsupported file type"))
        self.assertEqual(states["scan.pdf"], ("unreadable", "scanned PDF without a text layer"))
        self.assertEqual(states["prices.csv"], ("ready", None))
        self.assertEqual(pack.rows, 5)

    def test_the_fingerprint_changes_with_what_the_engine_reads_and_nothing_else(self):
        """36/1 (Z1): two runs on the same files get the same hashes; a changed file
        changes its own hash and the pack's. Hashes only, no text."""
        first = self.build([ALPHA + "/task"]).fingerprint()
        self.assertEqual(self.build([ALPHA + "/task"]).fingerprint(), first)
        self.assertEqual([path for path, _ in first["files"]], [
            ALPHA + "/task/notes.txt", ALPHA + "/task/photo.png", ALPHA + "/task/prices.csv",
            ALPHA + "/task/scan.pdf", ALPHA + "/task/sub/old.csv"])
        self.assertNotIn("Reference", str(first))
        self.write("alpha/task/prices.csv", "item,discount\nA-1,0.25\nA-2,0.2\n")
        second = self.build([ALPHA + "/task"]).fingerprint()
        self.assertNotEqual(second["pack"], first["pack"])
        changed = [path for (path, old), (_, new) in zip(first["files"], second["files"])
                   if old != new]
        self.assertEqual(changed, [ALPHA + "/task/prices.csv"])

    def test_scans_take_the_recognised_text_of_the_index(self):
        """O3: a scanned PDF and an image get the index's OCR pages (the image is
        never fetched); a scan the index still reads is unreadable for now, with a
        code the UI words; without a lookup nothing changes."""
        self.write("alpha/task/fax.tif", "tif")
        asked, fetched = [], []
        read = self.source.read
        self.source.read = lambda path: fetched.append(path) or read(path)
        answers = {
            "scan.pdf": {"state": "done", "pages": [
                {"page": 1, "text": "Bérleti szerződés\nKőszegi Ödön", "quality": 88},
                {"page": 2, "text": "aláírás", "quality": 31, "low_quality": True}]},
            "photo.png": {"state": "pending"},
            "fax.tif": {"state": "none"}}

        def lookup(pack_file):
            asked.append(pack_file.path)
            return answers[pack_file.path.rsplit("/", 1)[-1]]

        pack = self.build([ALPHA + "/task"], ocr_lookup=lookup)
        files = {f.path.rsplit("/", 1)[-1]: f for f in pack.files}
        self.assertEqual(["fax.tif", "photo.png", "scan.pdf"],
                         sorted(path.rsplit("/", 1)[-1] for path in asked))
        self.assertNotIn(ALPHA + "/task/photo.png", fetched)
        scan = files["scan.pdf"]
        self.assertEqual(("ready", None), (scan.status, scan.reason))
        self.assertEqual("[OCR page 1, 88%]\nBérleti szerződés\nKőszegi Ödön\n\n"
                         "[OCR page 2, 31%, low quality]\naláírás", scan.text)
        self.assertEqual({"pages": 2, "low_quality": 1}, scan.as_dict()["ocr"])
        self.assertEqual(("unreadable", "ocr_pending"),
                         (files["photo.png"].status, files["photo.png"].as_dict()["reason_code"]))
        self.assertEqual(("unreadable", "image without recognised text"),
                         (files["fax.tif"].status, files["fax.tif"].reason))
        store = TableStore()
        pack.load(store)
        self.assertIn("(recognised by OCR, 2 page(s), 1 of low quality)", pack.describe(store))

    def test_a_mail_or_archive_is_read_with_its_members_as_sources(self):
        """R-Kö1: the extractor reads the attachments of an .eml (a .zip alike);
        their tables keep the member in their path, and a scanned attachment does
        not make the whole message unreadable. An Outlook .msg is read the same way."""
        self.write("alpha/mail/levél.eml", "From: a")
        self.write("alpha/mail/régi.msg", "ole")
        base = fake_extract()

        def extract(path, content, max_rows):
            if not path.endswith(".eml"):
                return base(path, content, max_rows)
            return {"text": "From: a\nAttachments: 2", "truncated": False, "warnings": [
                {"code": "no_text_layer", "member": "scan.pdf"},
                {"code": "member_not_read", "member": "scan.pdf", "reason": "no text layer"}],
                "tables": [{"name": "kimutatás", "header": ["Név", "Összeg"],
                            "rows": [["Anna", 1]], "row_numbers": [2],
                            "source": {"file": "levél.eml \u203a kimutatás.csv",
                                       "container": "levél.eml", "member": "kimutatás.csv"}}]}

        pack = self.build([ALPHA + "/mail"], extract=extract)
        states = {f.path.rsplit("/", 1)[-1]: (f.status, f.reason) for f in pack.files}
        self.assertEqual(states["levél.eml"], ("ready", None))
        self.assertEqual(states["régi.msg"], ("ready", None))
        store = TableStore()
        pack.load(store)
        [entry] = store.catalog()
        self.assertEqual(entry["source"]["path"],
                         ALPHA + "/mail/levél.eml \u203a kimutatás.csv")
        self.assertEqual(entry["source"]["container_path"], ALPHA + "/mail/levél.eml")
        self.assertIn("TEXT", pack.describe(store))

    def test_absolute_result_folder_and_named_files(self):
        pack = self.build([ALPHA + "/task/prices.csv", ALPHA + "/task/sub",
                           ALPHA + "/task/prices.csv"], result_folder=ALPHA + "/task/sub")
        self.assertEqual([f.path for f in pack.files],
                         [ALPHA + "/task/prices.csv", ALPHA + "/task/sub/old.csv"])
        pack = self.build([ALPHA + "/task"], result_folder=ALPHA + "/task/sub")
        self.assertEqual(pack.skipped, [
            {"path": ALPHA + "/task/.hidden.csv", "reason": "hidden"},
            {"path": ALPHA + "/task/sub/old.csv", "reason": "result_folder"},
            {"path": ALPHA + "/task/~$prices.csv", "reason": "hidden"}])

    def test_the_box_save_folder_is_left_out_unless_named(self):
        self.write("alpha/ViveSec/2026-12/napi.txt", "earlier output")
        self.write("alpha/task/ViveSec/own.txt", "the user's own folder")
        wide = self.build([ALPHA])
        paths = [f.path for f in wide.files]
        self.assertNotIn(ALPHA + "/ViveSec/2026-12/napi.txt", paths)
        self.assertIn(ALPHA + "/task/ViveSec/own.txt", paths)
        self.assertIn({"path": ALPHA + "/ViveSec/2026-12/napi.txt", "reason": "result_folder"},
                      wide.skipped)
        for item in (ALPHA + "/ViveSec", ALPHA + "/ViveSec/2026-12",
                     ALPHA + "/ViveSec/2026-12/napi.txt"):
            pack = self.build([item])
            self.assertEqual([f.path for f in pack.files],
                             [ALPHA + "/ViveSec/2026-12/napi.txt"], item)
            self.assertEqual(pack.skipped, [])

    def test_a_top_level_pack_named_like_the_save_folder_is_a_source(self):
        # R-K11: the tester's reseller pack sat in "Vivesec/" at the drive root;
        # only the period folders the box saves into are our own outputs.
        self.write("alpha/Vivesec/ViVeSec_GYIK_technikai.txt", "AES-SIV")
        self.write("alpha/Vivesec/Termek/leiras.txt", "termékleírás")
        self.write("alpha/ViveSec/2026-12/napi.txt", "earlier output")
        self.write("alpha/ViveSec/2026/07/memo.txt", "earlier output")
        paths = [f.path for f in self.build([ALPHA]).files]
        self.assertIn(ALPHA + "/Vivesec/ViVeSec_GYIK_technikai.txt", paths)
        self.assertIn(ALPHA + "/Vivesec/Termek/leiras.txt", paths)
        self.assertNotIn(ALPHA + "/ViveSec/2026-12/napi.txt", paths)
        self.assertNotIn(ALPHA + "/ViveSec/2026/07/memo.txt", paths)
        for path, own in ((ALPHA + "/Vivesec/ViVeSec_GYIK_technikai.txt", False),
                          (ALPHA + "/ViveSec/2026-12/napi.txt", True),
                          (ALPHA + "/vivesec/2026-1/x.docx", True),
                          (ALPHA + "/ViveSec/Archiv/2026-12/x.docx", False),
                          (ALPHA + "/ViveSec/2026-12", False)):
            self.assertEqual(workpack.in_box_save_folder(path, [ALPHA]), own, path)

    def test_a_folder_or_file_marked_on_the_drive_is_left_out_unless_named(self):
        # AC9: the demo description with the expected answers sat beside the data.
        self.write("alpha/task/_kizart/use_case.txt", "expected answers")
        self.write("alpha/task/_Kizárt_bemutato.txt", "expected answers")
        wide = self.build([ALPHA + "/task"])
        paths = [f.path for f in wide.files]
        self.assertNotIn(ALPHA + "/task/_kizart/use_case.txt", paths)
        self.assertNotIn(ALPHA + "/task/_Kizárt_bemutato.txt", paths)
        self.assertIn(ALPHA + "/task/notes.txt", paths)
        self.assertIn({"path": ALPHA + "/task/_kizart/use_case.txt", "reason": "excluded"},
                      wide.skipped)
        self.assertIn({"path": ALPHA + "/task/_Kizárt_bemutato.txt", "reason": "excluded"},
                      wide.skipped)
        for item in (ALPHA + "/task/_kizart", ALPHA + "/task/_kizart/use_case.txt"):
            pack = self.build([item])
            self.assertEqual([f.path for f in pack.files],
                             [ALPHA + "/task/_kizart/use_case.txt"], item)
        # Naming a marked folder never reaches past the scope.
        with self.assertRaises(WorkPackError) as ctx:
            self.build([ALPHA + "/task/_kizart/../../../beta/task"])
        self.assertEqual(ctx.exception.status, 400)

    def test_other_drive_and_dot_dot_are_refused(self):
        with self.assertRaises(WorkPackError) as ctx:
            self.build([ALPHA + "/task", BETA + "/task"])
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("out_of_scope", 403))
        for path in (ALPHA + "/task/../../beta/task", ALPHA + "/./task", "task/prices.csv",
                     ALPHA + "//task"):
            with self.assertRaises(WorkPackError) as ctx:
                self.build([path])
            self.assertEqual(ctx.exception.code, "invalid_path", path)

    def test_the_drive_root_never_reaches_another_drive(self):
        pack = self.build([ALPHA])
        self.assertTrue(pack.files)
        self.assertTrue(all(f.path.startswith(ALPHA + "/") for f in pack.files))

    def test_files_the_caller_may_not_see(self):
        visible = lambda path: not path.endswith("prices.csv")  # noqa: E731
        pack = self.build([ALPHA + "/task"], visible=visible)
        self.assertNotIn(ALPHA + "/task/prices.csv", [f.path for f in pack.files])
        self.assertNotIn(ALPHA + "/task/prices.csv", [s["path"] for s in pack.skipped])
        with self.assertRaises(WorkPackError) as ctx:
            self.build([ALPHA + "/task/prices.csv", ALPHA + "/task/nothing.csv"],
                       visible=visible)
        self.assertEqual(ctx.exception.code, "missing")
        self.assertEqual(ctx.exception.items, [
            {"path": ALPHA + "/task/prices.csv", "reason": "not-found"},
            {"path": ALPHA + "/task/nothing.csv", "reason": "not-found"}])

    def test_nothing_usable(self):
        with self.assertRaises(WorkPackError) as ctx:
            self.build([ALPHA + "/task/~$prices.csv"])
        self.assertEqual(ctx.exception.code, "empty")
        self.assertEqual(ctx.exception.items, [{"path": ALPHA + "/task/~$prices.csv",
                                                "reason": "hidden"}])

    def test_limits_are_checked_before_anything_is_fetched(self):
        reads = []
        read = self.source.read
        self.source.read = lambda path: reads.append(path) or read(path)
        cases = [(Limits(max_files=4), "too_many_files"),
                 (Limits(max_bytes=100), "too_large"),
                 (Limits(max_file_bytes=200), "file_too_large")]
        for limits, code in cases:
            with self.assertRaises(WorkPackError) as ctx:
                self.build([ALPHA + "/task"], limits=limits)
            self.assertEqual((ctx.exception.code, ctx.exception.status), (code, 413))
        self.assertEqual(reads, [])

    def test_row_limit_is_shared_by_the_files(self):
        calls = []
        pack = self.build([ALPHA + "/task/prices.csv", ALPHA + "/task/sub/old.csv"],
                          extract=fake_extract(calls), limits=Limits(max_rows=5))
        self.assertEqual(calls, [(ALPHA + "/task/prices.csv", 5), (ALPHA + "/task/sub/old.csv", 1)])
        self.assertEqual(pack.rows, 5)
        with self.assertRaises(WorkPackError) as ctx:
            self.build([ALPHA + "/task/prices.csv", ALPHA + "/task/sub/old.csv"],
                       limits=Limits(max_rows=4))
        self.assertEqual(ctx.exception.code, "too_many_rows")

    def test_extraction_failures(self):
        self.write("alpha/task/bad.csv", "x")
        pack = self.build([ALPHA + "/task/bad.csv", ALPHA + "/task/prices.csv"])
        self.assertEqual([(f.status, f.reason) for f in pack.files],
                         [("unreadable", "the file is damaged"), ("ready", None)])

        def busy(path, content, max_rows):
            raise ExtractFailed(503, "extraction is busy")
        with self.assertRaises(WorkPackError) as ctx:
            self.build([ALPHA + "/task/prices.csv"], extract=busy)
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("extract_unavailable", 503))

    def test_load_and_describe_for_the_planner(self):
        pack = self.build([ALPHA + "/task"])
        store = TableStore()
        self.addCleanup(store.close)
        with self.assertRaises(ValueError):
            pack.describe(store)
        pack.load(store)
        names = [name for f in pack.files for name in f.loaded]
        self.assertEqual(names, ["prices", "old"])
        self.assertEqual(store.catalog()[0]["source"]["path"], ALPHA + "/task/prices.csv")
        text = pack.describe(store)
        self.assertIn("FILE %s/task/prices.csv (csv, " % ALPHA, text)
        self.assertIn("TABLE prices (4 rows; prices.csv): _row number (source row), item text, "
                      "discount number", text)
        self.assertIn("(2, 'A-1', 0.25)", text)
        self.assertNotIn("A-4", text)                     # three sample rows only
        self.assertIn("notes: Price list 2026", text)
        self.assertIn("percent columns (stored as fractions, 0.25 = 25%): discount", text)
        self.assertIn("TEXT 840 characters: Reference date: 2026-10-31.", text)
        self.assertIn("photo.png (png, 2.9 KB) UNREADABLE: unsupported file type", text)
        self.assertIn("LEFT OUT: %s/task/.hidden.csv (hidden)" % ALPHA, text)
        self.assertNotIn("secret", text)
        self.assertEqual(pack.as_dict()["files"][2]["engine_tables"], ["prices"])

    def test_summary_rows_stay_out_of_the_data_and_the_planner_is_told(self):
        self.write("alpha/sap/forgalom.csv", "partner,netto\nBramac,100\nBramac,50\n"
                   "Bramac Összeg,150\nTotal Kft.,30\nTotal Kft.,20\nTotal Kft. Összeg,50\n"
                   "Összeredmény,200\n")
        pack = self.build([ALPHA + "/sap"])
        store = TableStore()
        self.addCleanup(store.close)
        pack.load(store)
        self.assertEqual(pack.files[0].loaded, ["forgalom"])
        self.assertEqual(store.query("SELECT partner, sum(netto) AS s FROM forgalom GROUP BY "
                                     "partner ORDER BY s DESC")["rows"],
                         [["Bramac", 150], ["Total Kft.", 50]])
        text = pack.describe(store)
        self.assertIn("summary rows: the file's 2 subtotal rows, 1 total row are NOT in "
                      "forgalom", text)
        self.assertIn("They are in the table forgalom_totals (_row_kind: subtotal, total or "
                      "group)", text)
        self.assertIn("file total (row 8, \"Összeredmény\"): netto = 200.0", text)
        self.assertIn("TABLE forgalom_totals (3 rows; forgalom.csv): _row number (source row), "
                      "_row_kind text, partner text, netto number", text)
        self.assertNotIn("do NOT add up", text)

    def test_the_planner_takes_a_sheets_figure_from_a_total_row_its_rows_miss(self):
        # 45/2 (AG2): .62 Bramac 2023 5 608 205 087 summed from the rows, 5 608 497 733 in
        # the sheet's Összeredmény row
        self.write("alpha/sap/forgalom.csv", "partner,netto\nAlfa,100\nBeta,50\n"
                   "Összeredmény,180\n")
        pack = self.build([ALPHA + "/sap"])
        store = TableStore()
        self.addCleanup(store.close)
        pack.load(store)
        self.assertIn("the data rows do NOT add up to this file total: netto: the rows give 150, "
                      "the total row 180 (difference 30). The file total row is the figure of "
                      "the whole table: take every whole-table (sheet) figure from it "
                      "(forgalom_totals, _row_kind = 'total'), never from a SUM over forgalom",
                      pack.describe(store))

    def test_the_total_of_a_files_sheets_comes_from_their_same_periods(self):
        # 50/2 (AI2): .63 B3 added one sheet's earlier year into the current total
        store = TableStore()
        self.addCleanup(store.close)
        path = "/d/Forgalom 20231203.xlsx"
        for name, sheet, header, figures in (
                ("alfa", "Alfa 2023", ["Körzet", "Nettó 20220101 - 20221231", "Nettó 20220101 - "
                                      "20221203", "Nettó 20230101 - 20231203"], [100, 90, 60]),
                ("beta", "Beta 2023", ["Körzet", "Érték VJ", "Érték LJ"], [30, 20.5])):
            store.load(name, header, [["KELET"] + figures, ["Összeredmény"] + figures],
                      summaries=True, source={"file": "Forgalom 20231203.xlsx", "path": path,
                                              "sheet": sheet})
        self.assertEqual(workpack._file_total_notes(store, path), [
            "  TOTAL OF THE SHEETS (each sheet's own total row, the same periods): 2023 to "
            "12-03 = 80.5; 2022, the same period to 12-03 = 120; change -32.92%. Per sheet "
            "(2023 / 2022): Alfa 2023 60 / 90; Beta 2023 20.5 / 30. A total over the sheets "
            "adds exactly these columns; never a sheet's full year or another year's column, "
            "and never a SUM over the rows"])
        self.assertEqual(workpack._file_total_notes(store, "/d/other.xlsx"), [])


class StoreSourceTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.store = drivestore.DriveStore(self.root)
        room = self.store.create_room("Pénzügy")
        self.room = room
        folder = os.path.join(self.root, "rooms", "Pénzügy", "Október")
        os.makedirs(folder)
        with open(os.path.join(folder, "árlista.csv"), "w", encoding="utf-8") as handle:
            handle.write("item,discount\nA,1\n")

    def test_local_room_with_nfd_request(self):
        import unicodedata
        nfd = unicodedata.normalize("NFD", self.room + "/Október")
        pack = workpack.build(StoreSource(self.store), [nfd], scope.resolve(self.room),
                              fake_extract())
        self.assertEqual([f.path for f in pack.files], [self.room + "/Október/árlista.csv"])
        self.assertEqual(pack.rows, 1)
        self.assertEqual(pack.source, "store")

    def test_missing_folder(self):
        with self.assertRaises(WorkPackError) as ctx:
            workpack.build(StoreSource(self.store), [self.room + "/November"],
                           scope.resolve(self.room), fake_extract())
        self.assertEqual(ctx.exception.code, "missing")


class FakeHub:
    def __init__(self, files, errors=None, connected=True):
        self.files = files
        self.errors = errors or {}
        self.up = connected
        self.asked = []

    def connected(self):
        return self.up

    def get_file(self, user, path, timeout=30.0):
        self.asked.append((user, path))
        if path in self.errors:
            return {"error": self.errors[path]}, b""
        return {"path": path}, self.files[path]


class ChannelSourceTest(unittest.TestCase):
    def setUp(self):
        self.mirror = MetaMirror()
        self.files = {ALPHA + "/q3/a.csv": b"item,discount\nA,1\n",
                      ALPHA + "/q3/b.txt": b"memo"}
        self.mirror.upsert(ALPHA + "/q3", False, 1, 0)
        for path, content in self.files.items():
            self.mirror.upsert(path, True, 1, len(content))
        self.scope = scope.resolve(ALPHA)

    def test_files_are_asked_in_the_users_name(self):
        hub = FakeHub(self.files)
        pack = workpack.build(ChannelSource(self.mirror, hub, "anna"), [ALPHA + "/q3"],
                              self.scope, fake_extract())
        self.assertEqual(sorted(hub.asked), [("anna", ALPHA + "/q3/a.csv"),
                                             ("anna", ALPHA + "/q3/b.txt")])
        self.assertEqual(pack.source, "ws-fs")
        self.assertEqual([f.status for f in pack.files], ["ready", "ready"])

    def test_a_refused_file_stops_the_pack(self):
        hub = FakeHub(self.files, errors={ALPHA + "/q3/b.txt": "permission"})
        with self.assertRaises(WorkPackError) as ctx:
            workpack.build(ChannelSource(self.mirror, hub, "anna"), [ALPHA + "/q3"],
                           self.scope, fake_extract())
        self.assertEqual(ctx.exception.code, "missing")
        self.assertEqual(ctx.exception.items, [{"path": ALPHA + "/q3/b.txt",
                                                "reason": "permission"}])

    def test_no_channel(self):
        for hub in (FakeHub(self.files, connected=False),
                    FakeHub(self.files, errors={ALPHA + "/q3/a.csv": "channel-closed"})):
            with self.assertRaises(WorkPackError) as ctx:
                workpack.build(ChannelSource(self.mirror, hub, "anna"), [ALPHA + "/q3"],
                               self.scope, fake_extract())
            self.assertEqual((ctx.exception.code, ctx.exception.status),
                             ("source_unavailable", 503))


class RagExtractorTest(unittest.TestCase):
    def test_request_and_errors(self):
        sent = []

        def post(route, body):
            sent.append((route, body))
            return {"ok": True, "document": {"text": "x", "tables": []}}
        document = workpack.rag_extractor(post)(ALPHA + "/q3/a b.csv", b"\x00data", 7)
        self.assertEqual(document["text"], "x")
        self.assertEqual(sent, [("/rag/extract_document", {
            "path": "a b.csv", "content_b64": base64.b64encode(b"\x00data").decode(),
            "max_rows": 7})])

        class RagError(Exception):
            status = 415
            body = {"ok": False, "error": "unsupported file type: .png"}

        def refuse(route, body):
            raise RagError()
        with self.assertRaises(ExtractFailed) as ctx:
            workpack.rag_extractor(refuse)("/x.png", b"", 1)
        self.assertEqual((ctx.exception.status, str(ctx.exception)),
                         (415, "unsupported file type: .png"))

        def down(route, body):
            raise OSError("connection refused")
        with self.assertRaises(ExtractFailed) as ctx:
            workpack.rag_extractor(down)("/x.csv", b"", 1)
        self.assertEqual(ctx.exception.status, 503)


if __name__ == "__main__":
    unittest.main()
