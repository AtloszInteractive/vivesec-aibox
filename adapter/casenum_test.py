"""Case numbers (casenum.py): the template and its regex, the counter and the
register under concurrent issues, the per-app mode over the configuration, the
scheduler's entry, and the endpoints (the RAG and the model are mocked)."""
import base64
import datetime
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import casenum
import company_profile
import jobstore
import llm
import purpose
import querylog
import templates
from store_http_test import StandaloneHttpCase

DEC = datetime.date(2026, 12, 12)


def numbering(template, **kw):
    return casenum.clean_settings(dict({"template": template}, **kw))


class TemplateTest(unittest.TestCase):
    def test_the_examples_of_the_request(self):
        cases = (("BV-{ÉÉÉÉ}-{SORSZÁM:4}", {}, "BV-2026-0001"),
                 ("{ÉÉÉÉ}/{HH}/{SORSZÁM:3}", {}, "2026/12/001"),
                 ("VIZSG-{ÉÉ}-{SORSZÁM:5}", {}, "VIZSG-26-00001"),
                 ("{ELŐTAG}/{ÉÉÉÉ}/{SORSZÁM}", {"prefix": "BV"}, "BV/2026/1"),
                 ("BV-{YYYY}-{MM}-{SEQ:5}", {}, "BV-2026-12-00001"),
                 ("{PREFIX}_{yy}{seq:2}", {"prefix": "X"}, "X_2601"),
                 ("{sorszam} / {EEEE}", {"start": 42}, "42 / 2026"))
        for template, extra, expected in cases:
            found = numbering(template, **extra)
            self.assertEqual(expected, found.render(found.start, DEC), template)
            self.assertTrue(found.matches(expected), template)
        self.assertEqual(casenum.canonical(numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}").parts),
                         casenum.canonical(numbering("BV-{YYYY}-{SEQ:4}").parts))

    def test_the_regex_follows_the_template(self):
        bv = numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}")
        for good in ("BV-2026-0001", "bv-2026-0042", "BV-2027-12345"):
            self.assertTrue(bv.matches(good), good)
        for bad in ("2026/1", "BV-2026-001", "BV-26-0001", "BV-2026-0001x", "BV.2026-0001", ""):
            self.assertFalse(bv.matches(bad), bad)
        month = numbering("{ÉÉÉÉ}/{HH}/{SORSZÁM}")
        self.assertTrue(month.matches("2026/09/7"))
        self.assertFalse(month.matches("2026/13/7"))
        # Literals are literal: a dot or a bracket is no regex.
        dotted = numbering("A.{SEQ}(x)")
        self.assertTrue(dotted.matches("A.5(x)"))
        self.assertFalse(dotted.matches("AB5(x)"))

    def test_an_invalid_element_names_its_field(self):
        bad = ((dict(template="{ÉV}-{SORSZÁM}"), "template", "template_token"),
               (dict(template="BV-{ÉÉÉÉ}"), "template", "template_sequence"),
               (dict(template="{SEQ}-{SEQ}"), "template", "template_sequence"),
               (dict(template="BV-{SEQ"), "template", "template_brace"),
               (dict(template="BV}-{SEQ}"), "template", "template_brace"),
               (dict(template="{SEQ:0}"), "template", "template_width"),
               (dict(template="{SEQ:13}"), "template", "template_width"),
               (dict(template="{YYYY:2}{SEQ}"), "template", "template_token"),
               (dict(template="X" * 70 + "{SEQ}"), "template", "template_too_long"),
               (dict(template="{SEQ}", reset="yearly"), "reset", "reset_needs_year"),
               (dict(template="{YYYY}{SEQ}", reset="monthly"), "reset", "reset_needs_month"),
               (dict(template="{SEQ}", reset="daily"), "reset", "reset_unknown"),
               (dict(template="{PREFIX}{SEQ}"), "prefix", "prefix_required"),
               (dict(template="{SEQ}", prefix="B V"), "prefix", "prefix_chars"),
               (dict(template="{SEQ}", prefix=5), "prefix", "prefix_type"),
               (dict(template="{SEQ}", start=-1), "start", "start_range"),
               (dict(template="{SEQ}", start=True), "start", "start_type"),
               (dict(template="{SEQ}", start="x"), "start", "start_type"),
               (dict(template=7), "template", "template_type"))
        for raw, field, code in bad:
            with self.assertRaises(casenum.SettingsInvalid, msg=raw) as caught:
                casenum.clean_settings(raw)
            self.assertEqual((field, code), (caught.exception.field, caught.exception.code), raw)
        self.assertIsNone(casenum.clean_settings({"template": "  "}))
        self.assertIsNone(casenum.clean_settings(None))

    def test_a_typed_number_gets_a_code(self):
        bv = numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}")
        self.assertIsNone(casenum.check("BV-2026-0001", bv))
        self.assertEqual("case_ref_format", casenum.check("2026/1", bv))
        self.assertIsNone(casenum.check("2026/1", bv, known=lambda ref: ref == "2026/1"))
        self.assertEqual("case_ref_empty", casenum.check("  ", bv))
        self.assertEqual("case_ref_too_long", casenum.check("1" * 65, bv))
        self.assertEqual("case_ref_control", casenum.check("BV\x00", bv))
        self.assertIsNone(casenum.check("anything"))  # no template, no pattern


class RegisterTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.register = casenum.Register(self.dir.name)

    def test_two_new_cases_get_consecutive_numbers_and_a_peek_takes_none(self):
        bv = numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}")
        self.assertEqual("BV-2026-0001", self.register.peek(bv, DEC))
        self.assertEqual("BV-2026-0001", self.register.peek(bv, DEC))
        self.assertEqual("BV-2026-0001", self.register.issue(bv, "main", "lars", DEC))
        self.assertEqual("BV-2026-0002", self.register.issue(bv, "main", "anna", DEC))
        self.assertEqual("BV-2026-0003", self.register.peek(bv, DEC))
        # Another process (another Register on the folder) goes on from there.
        self.assertEqual("BV-2026-0003",
                         casenum.Register(self.dir.name).issue(bv, "main", "lars", DEC))
        self.assertEqual("BV-2026-0004", self.register.issue(bv, "main", "lars", DEC))

    def test_the_count_starts_again_by_the_reset(self):
        yearly = numbering("{ÉÉÉÉ}/{SORSZÁM:3}", reset="yearly", start=5)
        self.assertEqual("2026/005", self.register.issue(yearly, "main", "u", DEC))
        self.assertEqual("2026/006", self.register.issue(yearly, "main", "u", DEC))
        self.assertEqual("2027/005", self.register.issue(yearly, "main", "u",
                                                         datetime.date(2027, 1, 2)))
        monthly = numbering("M{ÉÉ}{HH}-{SEQ}", reset="monthly")
        self.assertEqual("M2612-1", self.register.issue(monthly, "main", "u", DEC))
        self.assertEqual("M2701-1", self.register.issue(monthly, "main", "u",
                                                        datetime.date(2027, 1, 1)))
        never = numbering("{ÉÉÉÉ}-{SEQ}")
        self.assertEqual("2026-1", self.register.issue(never, "main", "u", DEC))
        self.assertEqual("2027-2", self.register.issue(never, "main", "u",
                                                       datetime.date(2027, 1, 1)))

    def test_a_change_of_the_settings_never_issues_a_number_twice(self):
        old = numbering("{SORSZÁM}")
        for _ in range(3):
            self.register.issue(old, "main", "u", DEC)
        # A typed existing case number is taken too.
        self.register.note("5", "main", "anna")
        padded = numbering("{SEQ}", start=2)  # same series: the count goes on
        self.assertEqual("4", self.register.issue(padded, "main", "u", DEC))
        self.assertEqual("6", self.register.issue(padded, "main", "u", DEC))  # 5 is used
        # A new template starts a new series at its start, skipping what exists.
        again = numbering("{SEQ:1}")
        self.assertEqual("7", self.register.issue(again, "main", "u", DEC))
        # A higher start jumps forward; a lower one does not go back.
        self.assertEqual("100", self.register.issue(numbering("{SEQ}", start=100),
                                                    "main", "u", DEC))
        self.assertEqual("101", self.register.issue(numbering("{SEQ}", start=1),
                                                    "main", "u", DEC))

    def test_concurrent_issues_never_share_a_number(self):
        bv = numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}")
        other = casenum.Register(self.dir.name)  # a second process on the folder
        issued, errors = [], []

        def work(register, n):
            try:
                for _ in range(n):
                    issued.append(register.issue(bv, "main", "u", DEC))
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        threads = [threading.Thread(target=work, args=(self.register if i % 2 else other, 15))
                   for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([], errors)
        self.assertEqual(120, len(issued))
        self.assertEqual(["BV-2026-%04d" % i for i in range(1, 121)], sorted(issued))
        with open(os.path.join(self.dir.name, casenum.COUNTERS), encoding="utf-8") as handle:
            counters = json.load(handle)
        self.assertEqual([120], list(counters["series"][bv.series].values()))

    def test_the_list_is_per_app_and_per_user(self):
        bv = numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}")
        first = self.register.issue(bv, "matrix", "Lars", DEC, now=100)
        second = self.register.issue(bv, "matrix", "anna", DEC, now=200)
        self.register.issue(bv, "office", "lars", DEC, now=300)
        self.assertTrue(self.register.note(second, "matrix", "lars", now=400))
        self.assertFalse(self.register.note(second, "matrix", "LARS", now=500))  # only the first
        self.register.note("2026/77", "matrix", "anna", now=600)
        lars = self.register.entries("matrix", "lars")
        self.assertEqual([second, first], [c["case_ref"] for c in lars["cases"]])
        self.assertEqual(2, lars["total"])
        everyone = self.register.entries("matrix")
        self.assertEqual(["2026/77", second, first], [c["case_ref"] for c in everyone["cases"]])
        self.assertEqual([first], [c["case_ref"] for c in
                                   self.register.entries("matrix", "lars", "0001")["cases"]])
        self.assertTrue(self.register.known("bv-2026-0001", "matrix", "lars"))
        self.assertFalse(self.register.known(first, "matrix", "anna"))
        self.assertFalse(self.register.known(first, "matrix", ""))
        self.assertTrue(self.register.known(first, "matrix"))
        self.assertFalse(self.register.known("2026/77", "office"))

    def test_the_scheduler_gets_the_same_or_a_new_number(self):
        bv = numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}")
        folder = self.dir.name
        first = casenum.case_ref_for_run(folder, bv, "matrix", "lars", "same", day=DEC)
        self.assertEqual("BV-2026-0001", first)
        self.assertEqual(first, casenum.case_ref_for_run(folder, bv, "matrix", "lars", "same",
                                                         previous=first, day=DEC))
        self.assertEqual("BV-2026-0002", casenum.case_ref_for_run(folder, bv, "matrix", "lars",
                                                                  "new", previous=first, day=DEC))
        self.assertEqual("2026/1", casenum.case_ref_for_run(folder, None, "matrix", "lars", "same",
                                                            previous="2026/1"))
        self.assertIsNone(casenum.case_ref_for_run(folder, None, "matrix", "lars", "same"))
        with self.assertRaises(casenum.CaseNumberError):
            casenum.case_ref_for_run(folder, None, "matrix", "lars", "new")
        with self.assertRaises(ValueError):
            casenum.case_ref_for_run(folder, bv, "matrix", "lars", "weekly")


class ModeTest(unittest.TestCase):
    def test_the_mode_of_the_app_over_the_configuration(self):
        bv = purpose.settings({"ADAPTER_PURPOSE": "required", "ADAPTER_PURPOSE_FIELDS": "case_ref",
                               "ADAPTER_CASE_REF_PATTERN": r"[0-9]+(/[0-9]+)*"})
        new = purpose.settings({})
        both = purpose.settings({"ADAPTER_PURPOSE": "required"})
        self.assertIs(bv, purpose.effective(bv, None))  # never chosen: BV stays required
        self.assertIs(bv, purpose.effective(bv, "required"))
        self.assertEqual("optional", purpose.effective(bv, "optional")["mode"])
        self.assertEqual("off", purpose.effective(bv, "off")["mode"])
        self.assertEqual(("optional", "case_ref"),
                         (purpose.effective(new, "optional")["mode"],
                          purpose.effective(new, "optional")["fields"]))
        self.assertEqual(("required", "case_ref"),
                         (purpose.effective(new, "required")["mode"],
                          purpose.effective(new, "required")["fields"]))
        self.assertIs(new, purpose.effective(new, "off"))
        # Off keeps the legal basis of a configuration that asks for one too.
        kept = purpose.effective(both, "off")
        self.assertEqual(("optional", ["legal_basis"]),
                         (kept["mode"], purpose.offered(kept)))

    def test_the_template_replaces_the_configured_pattern(self):
        bv = purpose.settings({"ADAPTER_PURPOSE": "required", "ADAPTER_PURPOSE_FIELDS": "case_ref",
                               "ADAPTER_CASE_REF_PATTERN": r"[0-9]+(/[0-9]+)*"})
        with self.assertRaises(purpose.PurposeError):
            purpose.parse({"case_ref": "BV-2026-0001"}, bv)
        config = purpose.with_numbering(bv, numbering("BV-{ÉÉÉÉ}-{SORSZÁM:4}"),
                                        known=lambda ref: ref == "2026/1")
        self.assertEqual({"case_ref": "BV-2026-0001"},
                         purpose.parse({"case_ref": "BV-2026-0001"}, config))
        self.assertEqual({"case_ref": "2026/1"}, purpose.parse({"case_ref": "2026/1"}, config))
        with self.assertRaises(purpose.PurposeError) as caught:
            purpose.parse({"case_ref": "2026/2"}, config)
        self.assertEqual("case_ref_format", caught.exception.reason)
        self.assertTrue(purpose.public(config)["case_numbering"])
        self.assertIs(bv, purpose.with_numbering(bv, None))

    def test_the_profile_keeps_the_mode_and_the_numbering_per_app(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        shared = os.path.join(temp.name, "company")
        matrix = company_profile.CompanyProfile(None, shared, "matrix")
        office = company_profile.CompanyProfile(None, shared, "office")
        self.assertIsNone(matrix.case_ref_choice())
        matrix.set_case_ref_required(True, "admin", 0)
        self.assertIs(True, matrix.case_ref_choice())
        matrix.set_case_settings("admin", 1, mode="optional",
                                 numbering={"template": "{SEQ}", "prefix": "", "start": 1,
                                            "reset": "never"})
        self.assertEqual("optional", matrix.case_ref_choice())
        self.assertEqual("{SEQ}", matrix.case_numbering()["template"])
        self.assertIsNone(office.case_ref_choice())
        self.assertIsNone(office.case_numbering())
        # The earlier switch is the latest word when it is used again.
        matrix.set_case_ref_required(True, "admin", 2)
        self.assertIs(True, matrix.case_ref_choice())
        matrix.set_case_settings("admin", 3, clear_numbering=True)
        self.assertIsNone(matrix.case_numbering())
        settings = [e.get("setting") for e in reversed(matrix.history())]
        self.assertEqual(["case_ref_required", "case_ref_mode", "case_numbering",
                          "case_ref_mode", "case_ref_required", "case_numbering"], settings)
        with self.assertRaises(company_profile.ProfileInvalid):
            matrix.set_case_settings("admin", 4, mode="sometimes")


class CaseHttpTest(unittest.TestCase):
    """The paired channel (VVS-User): issuing, checking, the list, the log, the jobs."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {
            "ADAPTER_PKI_DIR": cls.temp.name + "/pki",
            "ADAPTER_FILES_DIR": cls.temp.name + "/files",
            "ADAPTER_FEEDBACK_DIR": cls.temp.name + "/feedback",
            "ADAPTER_JOBS_DIR": cls.temp.name + "/jobs",
            "ADAPTER_SESSION_DIR": cls.temp.name + "/sessions",
            "ADAPTER_STORAGE_MODE": "off",
            "ADAPTER_META_PATH": "",
        }):
            import service
        cls.service = service

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        import session
        service = self.service
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.logdir = os.path.join(self.dir.name, "log")
        self.company = company_profile.CompanyProfile(
            templates.TemplateStore(os.path.join(self.dir.name, "templates")))
        self.company.set_case_settings("admin", 0, numbering={
            "template": "BV-{ÉÉÉÉ}-{SORSZÁM:4}", "prefix": "", "start": 1, "reset": "yearly"})
        contexts = [{"text": "Kovács János 2026-ban két látogatót fogadott.",
                     "source_path": "/storage/drives/finance/visits.txt", "page_number": 1,
                     "chunk_id": "c1", "score": 0.8}]
        # BV today: required, digits and slashes only.
        bv = purpose.settings({"ADAPTER_PURPOSE": "required", "ADAPTER_PURPOSE_FIELDS": "case_ref",
                               "ADAPTER_CASE_REF_PATTERN": r"[0-9]+(?:/[0-9]+)*"})
        for target, name, value in (
                (service, "SESSIONS", session.SessionManager()),
                (service, "JOBS", jobstore.JobStore(os.path.join(self.dir.name, "jobs"))),
                (service, "PURPOSE", bv), (service, "COMPANY", self.company),
                (service, "QUERY_LOG", querylog.QueryLog(self.logdir)),
                (service, "_case_day", lambda: DEC),
                (service, "rag_post_json", lambda path, body: {"contexts": contexts}),
                (llm, "_chat", lambda *a, **k: ("Két látogatót fogadott [#1].", 0, 0)),
                (llm, "GENERATE", "on"), (llm, "TITLES", False),
                (llm, "condense", lambda query, history, lang: (query, False))):
            guard = patch.object(target, name, value)
            guard.start()
            self.addCleanup(guard.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), service.Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, body, user="lars"):
        headers = {"Content-Type": "application/json", "VVS-User": user,
                   "VVS-Drive": base64.urlsafe_b64encode(b"/storage/drives/finance").decode()}
        req = urllib.request.Request("http://127.0.0.1:%d/api/v1/%s"
                                     % (self.server.server_port, path),
                                     data=json.dumps(body).encode("utf-8"), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def ask(self, body, user="lars"):
        return self.request("ui/query", dict({"query": "Ki látogatta Kovács Jánost?"}, **body),
                            user=user)

    def test_two_new_cases_get_consecutive_numbers(self):
        """Acceptance: BV-{ÉÉÉÉ}-{SORSZÁM:4} -> BV-2026-0001, BV-2026-0002."""
        status, out = self.request("ui/case-numbers/next", {})
        self.assertEqual((200, "BV-2026-0001", True), (status, out["next"], out["case_numbering"]))
        self.assertEqual("BV-2026-0001", self.request("ui/case-numbers/next", {})[1]["next"])
        status, out = self.ask({"case_mode": "new"})
        self.assertEqual((200, "BV-2026-0001"), (status, out.get("case_ref_issued")), out)
        status, out = self.ask({"case_mode": "new", "case_ref": "ignored"}, user="anna")
        self.assertEqual((200, "BV-2026-0002"), (status, out.get("case_ref_issued")), out)
        self.assertEqual("BV-2026-0003", self.request("ui/case-numbers/next", {})[1]["next"])
        # A question of an existing case takes no number.
        status, out = self.ask({"case_mode": "existing", "case_ref": "BV-2026-0001"})
        self.assertEqual(200, status, out)
        self.assertNotIn("case_ref_issued", out)
        self.assertEqual("BV-2026-0003", self.request("ui/case-numbers/next", {})[1]["next"])
        status, out = self.request("status", {})
        self.assertEqual(("required", True), (out["app"]["purpose"]["mode"],
                                              out["app"]["purpose"]["case_numbering"]))

    def test_a_number_without_the_form_is_refused(self):
        status, out = self.ask({"case_mode": "existing", "case_ref": "2026/1"})
        self.assertEqual((400, "purpose_invalid", "case_ref_format", "case_ref"),
                         (status, out["error"], out["reason"], out["field"]), out)
        status, out = self.ask({"case_mode": "existing"})
        self.assertEqual((400, "case_ref_empty"), (status, out["reason"]))
        status, out = self.ask({"case_mode": "maybe"})
        self.assertEqual((400, "case_mode_invalid"), (status, out["error"]))
        status, out = self.ask({})
        self.assertEqual((428, "purpose_required"), (status, out["error"]))  # BV: still required
        status, out = self.request("ui/case-numbers/validate", {"case_ref": "2026/1"})
        self.assertEqual((200, False, "case_ref_format"), (status, out["valid"], out["code"]))
        status, out = self.request("ui/case-numbers/validate", {"case_ref": " BV-2026-0099 "})
        self.assertEqual((True, None, "BV-2026-0099", False),
                         (out["valid"], out["code"], out["case_ref"], out["known"]))
        self.assertEqual("case_ref_empty",
                         self.request("ui/case-numbers/validate", {})[1]["code"])

    def test_an_earlier_number_is_listed_and_continued(self):
        """Acceptance: the earlier number is in the list of its user and can be
        continued, even after the template changed; others do not see it."""
        issued = self.ask({"case_mode": "new"})[1]["case_ref_issued"]
        self.ask({"case_mode": "new"}, user="anna")
        status, out = self.request("ui/case-numbers/list", {})
        self.assertEqual((200, "own", [issued]),
                         (status, out["scope"], [c["case_ref"] for c in out["cases"]]), out)
        self.assertEqual([], self.request("ui/case-numbers/list", {"q": "0002"})[1]["cases"])
        with patch.object(self.service, "LEADERS", frozenset({"vera"})):
            out = self.request("ui/case-numbers/list", {}, user="vera")[1]
            self.assertEqual(("all", 2), (out["scope"], out["total"]))
        self.assertEqual(403, self.request("ui/case-numbers/list", {}, user="")[0])
        self.company.set_case_settings("admin", self.company.state()["revision"], numbering={
            "template": "{ÉÉÉÉ}/{SORSZÁM:3}", "prefix": "", "start": 1, "reset": "never"})
        status, out = self.ask({"case_mode": "existing", "case_ref": issued})
        self.assertEqual(200, status, out)
        status, out = self.request("ui/case-numbers/validate", {"case_ref": issued})
        self.assertEqual((True, True), (out["valid"], out["known"]))
        # Not anna's: the old form does not pass for her.
        status, out = self.ask({"case_mode": "existing", "case_ref": issued}, user="anna")
        self.assertEqual((400, "case_ref_format"), (status, out.get("reason")))
        self.assertEqual("2026/001", self.request("ui/case-numbers/next", {})[1]["next"])

    def test_the_log_and_the_jobs_filtered_by_the_case(self):
        """Acceptance: the query log filtered by the case number shows every
        question and task of the case; the job list filters on the server."""
        issued = self.ask({"case_mode": "new"})[1]["case_ref_issued"]
        self.assertEqual(200, self.ask({"case_mode": "existing", "case_ref": issued})[0])
        status, sub = self.request("ui/ask", {"query": "Ki?", "case_mode": "existing",
                                              "case_ref": issued})
        self.assertEqual(202, status, sub)
        status, other = self.request("ui/ask", {"query": "Más?", "case_ref": "BV-2026-00011"})
        self.assertEqual(202, status, other)
        for job in (sub, other):
            deadline = time.time() + 20
            while time.time() < deadline:
                done = self.request("ui/poll", {"job_id": job["job_id"], "timeout": 2})[1]
                if done.get("status") != "pending":
                    break
        for _ in range(100):
            records = querylog.QueryLog(self.logdir).read(DEC - datetime.timedelta(days=400),
                                                          datetime.date.today())["records"]
            if sum(1 for r in records if r.get("kind") == "ask") >= 4:
                break
            time.sleep(0.05)
        status, log = self.request("ui/querylog", {"case_ref": issued, "case_ref_exact": True})
        self.assertEqual(200, status, log)
        self.assertEqual({issued}, {r["case_ref"] for r in log["records"]})
        self.assertEqual(3, [r["kind"] for r in log["records"]].count("ask"), log["records"])
        # Without `case_ref_exact` the filter is "contains", as before.
        status, log = self.request("ui/querylog", {"case_ref": issued})
        self.assertIn("BV-2026-00011", {r["case_ref"] for r in log["records"]})
        status, jobs = self.request("ui/jobs/list", {"origin": "chat", "case_ref": issued.lower()})
        self.assertEqual([sub["job_id"]], [j["job_id"] for j in jobs["jobs"]])
        self.assertEqual(issued, jobs["jobs"][0]["case_ref"])

    def test_a_conversation_keeps_its_case_number(self):
        status, created = self.request("ui/conversations/create", {"title": "Ügy"})
        cid = created["conversation"]["id"]
        status, out = self.ask({"case_mode": "new", "conversation_id": cid})
        self.assertEqual(200, status, out)
        status, got = self.request("ui/conversations/get", {"conversation_id": cid})
        self.assertEqual(out["case_ref_issued"], got["conversation"]["case_ref"])
        listed = self.request("ui/conversations/list", {})[1]
        self.assertIn(out["case_ref_issued"],
                      [c.get("case_ref") for c in listed["conversations"]])

    def test_without_numbering_the_configuration_decides_as_before(self):
        self.company.set_case_settings("admin", self.company.state()["revision"],
                                       clear_numbering=True)
        status, out = self.ask({"case_mode": "new"})
        self.assertEqual((400, "case_numbering_off"), (status, out["error"]))
        self.assertEqual(200, self.ask({"case_ref": "2026/1113/2310"})[0])
        self.assertEqual(400, self.ask({"case_ref": "BV-2026-0001"})[0])
        out = self.request("ui/case-numbers/next", {})[1]
        self.assertEqual((False, None), (out["case_numbering"], out["next"]))

    def test_a_saved_file_names_its_case(self):
        self.assertEqual("BV-2026-0001 2026-12-12 10-00 Jelentés.docx",
                         self.service._case_file_name("2026-12-12 10-00 Jelentés.docx",
                                                      {"case_ref": "BV-2026-0001"}))
        self.assertEqual("2026-1113-2310 a.docx",
                         self.service._case_file_name("a.docx", {"case_ref": "2026/1113/2310"}))
        self.assertEqual("a.docx", self.service._case_file_name("a.docx", {}))

    def test_the_scheduler_entry_uses_the_apps_numbering(self):
        first = self.service.case_ref_for_run("lars", "same")
        self.assertEqual("BV-2026-0001", first)
        self.assertEqual(first, self.service.case_ref_for_run("lars", "same", first))
        self.assertEqual("BV-2026-0002", self.service.case_ref_for_run("lars", "new", first))
        self.assertIn(first, [c["case_ref"] for c in self.request(
            "ui/case-numbers/list", {})[1]["cases"]])


class CaseAdminHttpTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.tpl = templates.TemplateStore(os.path.join(self.dir.name, "templates"))
        self.company = company_profile.CompanyProfile(self.tpl)
        for name, value in (("TEMPLATES", self.tpl), ("COMPANY", self.company),
                            ("_case_day", lambda: DEC)):
            patcher = patch.object(self.service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def send(self, path, body=None, method="POST", **who):
        who.setdefault("drives", ())
        headers = self.headers(**who)
        headers.pop("VVS-Drive")
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, raw, _ = self.request(method, path, data, headers)
        return status, (json.loads(raw.decode("utf-8")) if raw else {})

    def test_only_administrators_change_it_and_every_change_is_kept(self):
        base = "/api/v1/ui/admin/case-numbers"
        for path, body in ((base, {}), (base + "/save", {"base": 0, "mode": "required"}),
                           (base + "/preview", {"template": "{SEQ}"})):
            status, out = self.send(path, body, roles=("analyst",))
            self.assertEqual((403, "forbidden"), (status, out.get("error")), path)
        status, view = self.send(base, method="GET")
        self.assertEqual((200, None, None, 0), (status, view["mode"], view["numbering"],
                                                view["revision"]), view)
        status, out = self.send(base + "/save", {"base": 0, "numbering": {
            "template": "BV-{ÉÉÉÉ}-{ÉV}-{SORSZÁM}"}})
        self.assertEqual((400, "invalid_case_numbering", "template", "template_token"),
                         (status, out["error"], out["field"], out["code"]))
        status, out = self.send(base + "/save", {"base": 0, "mode": "always"})
        self.assertEqual((400, "mode"), (status, out["field"]))
        status, out = self.send(base + "/save", {"base": 0, "numbering": {
            "template": "{SEQ}", "start": -5}})
        self.assertEqual((400, "start"), (status, out["field"]))
        status, view = self.send(base + "/save", {"base": 0, "mode": "required", "numbering": {
            "template": "BV-{ÉÉÉÉ}-{SORSZÁM:4}", "start": 1, "reset": "yearly"}})
        self.assertEqual((200, "required", "BV-2026-0001", 1),
                         (status, view["mode"], view["next"], view["revision"]), view)
        self.assertEqual("BV-{ÉÉÉÉ}-{SORSZÁM:4}", view["numbering"]["template"])
        status, out = self.send(base + "/save", {"base": 0, "mode": "off"})
        self.assertEqual((409, "profile_changed"), (status, out["error"]))
        status, preview = self.send(base + "/preview", {"template": "{ELŐTAG}/{ÉÉÉÉ}/{SEQ:3}",
                                                        "prefix": "VIZSG", "start": 7})
        self.assertEqual((200, "VIZSG/2026/007"), (status, preview["next"]), preview)
        status, out = self.send(base + "/preview", {"template": "{ELŐTAG}/{SEQ}"})
        self.assertEqual((400, "prefix"), (status, out["field"]))
        self.assertEqual(self.company.state()["revision"], 1)  # the preview keeps nothing
        events = [e for e in self.store.tail_events() if e["action"] == "case_numbers_settings"]
        self.assertEqual(1, len(events))
        settings = sorted(e.get("setting") for e in self.company.history())
        self.assertEqual(["case_numbering", "case_ref_mode"], settings)
        status, view = self.send(base + "/save", {"base": 1, "numbering": None})
        self.assertEqual((200, None, None), (status, view["numbering"], view["next"]))


if __name__ == "__main__":
    unittest.main()
