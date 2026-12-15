"""Learning structured sources from a sample file (E28b).

A contact list whose columns the profile does not know: the name rules and the
model's answer make a draft, the accepted draft becomes a validated source that
imports, a renamed column is matched once recorded, and no cell value leaves
through an answer or the log.
"""
import base64
import contextlib
import copy
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import domain_profile  # noqa: E402
import service  # noqa: E402
import source_learning as sl  # noqa: E402
import structured_import  # noqa: E402
from graph_store import MemoryGraphStore  # noqa: E402
from llm_client import LLMError  # noqa: E402

HEADER = ["Sorszám", "Fogvatartott neve", "Fogvatartott nyilvántartási száma",
          "Kapcsolattartó neve", "Születési hely", "Születési idő", "Anyja neve",
          "Kapcsolat jellege", "Mobil", "Email cím", "Lakcím", "Engedély kezdete",
          "Engedély vége", "Megjegyzés", "Törölve"]
ROWS = [
    ["K-1", "Sas Tibor", "NY-1001", "Kerekes Ilona", "Eger", "1955.02.03", "Fekete Mária",
     "anyja", "+36 20 777 1111", "ilona@example.hu", "3300 Eger, Fő u. 1.", "2026-01-01",
     "2026-12-31", "titkos megjegyzés", ""],
    ["K-2", "Sas Péter", "NY-1002", "Kerekes Ilona", "Eger", "1955.02.03", "Fekete Mária",
     "anyja", "+36 20 777 1111", "ilona@example.hu", "3300 Eger, Fő u. 1.", "2026-02-01",
     "", "", ""],
]
SECRET_CELLS = ("Sas Tibor", "Kerekes Ilona", "NY-1001", "Fekete Mária", "+36 20 777 1111",
                "ilona@example.hu", "titkos megjegyzés")


def csv_bytes(header, rows):
    lines = [";".join(header)] + [";".join(r) for r in rows]
    return ("\n".join(lines) + "\n").encode("utf-8")


class ScriptedLLM:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.seen = answer, error, []

    def json_call(self, system, user, schema, max_tokens=4096, retries=1):
        self.seen.append(user)
        if self.error:
            raise self.error
        return self.answer


def roles(draft):
    return {c["column"]: (c["role"], c["subtype"], c["of"], c.get("relation"))
            for c in draft["columns"]}


class LearnTest(unittest.TestCase):
    def setUp(self):
        self.profile = domain_profile.load("bv")
        self.raw = csv_bytes(HEADER, ROWS)

    def test_a_customer_number_column_is_the_persons_registry_number(self):
        for header in ("Ügyfélazonosító", "Ügyfélkód", "Customer number", "Kundennummer"):
            self.assertEqual("registry_number", sl.rule_roles([header, "Név"], ["", ""])[0],
                             header)

    def test_name_rules_read_an_unknown_contact_list_without_the_model(self):
        draft = sl.learn(self.profile, self.raw, "kapcsolattartok_2026.csv")
        got = roles(draft)
        self.assertEqual("off", draft["model"])
        self.assertEqual(("record_id", "", "", None), got["Sorszám"])
        self.assertEqual(("person", "inmate", "", None), got["Fogvatartott neve"])
        self.assertEqual(("person", "contact", "", None), got["Kapcsolattartó neve"])
        # A property goes to the person it names, else to the nearest one on its left.
        self.assertEqual("Fogvatartott neve", got["Fogvatartott nyilvántartási száma"][2])
        for column in ("Születési hely", "Születési idő", "Anyja neve"):
            self.assertEqual("Kapcsolattartó neve", got[column][2], column)
        self.assertEqual(("phone", "", "Kapcsolattartó neve", "USES"), got["Mobil"])
        self.assertEqual(("email", "", "Kapcsolattartó neve", "USES"), got["Email cím"])
        self.assertEqual(("address", "", "Kapcsolattartó neve", "RESIDES_AT"), got["Lakcím"])
        self.assertEqual(("ignore", "text"), (got["Törölve"][0], got["Megjegyzés"][0]))
        self.assertEqual([{"type": "CONTACT_OF", "from": "Kapcsolattartó neve",
                           "to": "Fogvatartott neve", "start": "Engedély kezdete",
                           "end": "Engedély vége", "label": "Kapcsolat jellege"}],
                         draft["relations"])
        self.assertEqual(("kapcsolattartok 2026", 2), (draft["name"], draft["rows"]))
        kinds = {c["column"]: c["kind"] for c in draft["columns"]}
        self.assertEqual(("phone", "date", "empty"),
                         (kinds["Mobil"], kinds["Engedély kezdete"], kinds["Törölve"]))

    def test_the_model_sees_the_samples_but_the_draft_carries_no_cell(self):
        answer = {"columns": [
            {"column": "Sorszám", "role": "record_id"},
            {"column": "Fogvatartott neve", "role": "person", "subtype": "inmate"},
            {"column": "Kapcsolattartó neve", "role": "person", "subtype": "visitor"},
            {"column": "Mobil", "role": "phone", "of": "Fogvatartott neve"},
            {"column": "Megjegyzés", "role": "ignore"},
            {"column": "Ismeretlen", "role": "person"},
            {"column": "Lakcím", "role": "nonsense"}],
            "relations": [{"type": "VISITED", "from": "Kapcsolattartó neve",
                           "to": "Fogvatartott neve"},
                          {"type": "CALLED", "from": "Mobil", "to": "Fogvatartott neve"},
                          {"type": "RELATED_TO", "from": "Mobil", "to": "Lakcím"}]}
        llm = ScriptedLLM(answer)
        draft = sl.learn(self.profile, self.raw, "k.csv", llm=llm)
        self.assertIn("Kerekes Ilona", llm.seen[0])
        dumped = json.dumps(draft, ensure_ascii=False)
        for cell in SECRET_CELLS:
            self.assertNotIn(cell, dumped)
        got = roles(draft)
        self.assertEqual("used", draft["model"])
        self.assertEqual(("person", "visitor"), got["Kapcsolattartó neve"][:2])
        # Its own phone is held (USES), not called: the model's CALLED gives the owner only.
        self.assertEqual(("phone", "", "Fogvatartott neve", "USES"), got["Mobil"])
        self.assertEqual("ignore", got["Megjegyzés"][0])
        # What the model left out or got wrong stays with the rules.
        self.assertEqual(("address", "RESIDES_AT"), (got["Lakcím"][0], got["Lakcím"][3]))
        self.assertEqual("model", next(c["source"] for c in draft["columns"]
                                       if c["column"] == "Mobil"))
        self.assertEqual("rule", next(c["source"] for c in draft["columns"]
                                      if c["column"] == "Lakcím"))
        self.assertEqual(["VISITED"], [r["type"] for r in draft["relations"]])

    def test_a_record_id_the_model_missed_comes_from_the_rules(self):
        llm = ScriptedLLM({"columns": [{"column": "Sorszám", "role": "ignore"}],
                           "relations": []})
        draft = sl.learn(self.profile, self.raw, "k.csv", llm=llm)
        self.assertEqual("record_id", roles(draft)["Sorszám"][0])

    def ids(self, header, rows):
        draft = sl.learn(self.profile, csv_bytes(header, rows), "x.csv")
        return [c["column"] for c in draft["columns"] if c["role"] == "record_id"]

    def test_a_unique_key_like_column_is_suggested_as_the_record_id(self):
        rows = [["A-1", "Sas Tibor", "x"], ["A-2", "Sas Péter", "x"]]
        self.assertEqual(["Order"], self.ids(["Order", "Név", "Típus"], rows))
        self.assertEqual(["Incident"], self.ids(["Név", "Incident", "Típus"],
                                                [["a", "A-1", "x"], ["b", "A-2", "y"]]))
        # No key-like name: the first column, when all its values differ.
        self.assertEqual(["Tétel"], self.ids(["Tétel", "Típus"], [["a", "x"], ["b", "x"]]))

    def test_without_a_unique_column_a_unique_combination_is_suggested(self):
        rows = [["A", "1", "x"], ["A", "2", "x"], ["B", "1", "x"]]
        self.assertEqual(["Gép", "Műszak"], self.ids(["Gép", "Műszak", "Típus"], rows))

    def test_no_row_number_is_ever_invented_for_duplicate_rows(self):
        rows = [["A", "1"], ["A", "1"]]
        self.assertEqual([], self.ids(["Gép", "Műszak"], rows))
        # An empty cell makes a column no key.
        self.assertEqual([], self.ids(["Order", "Típus"], [["A-1", "x"], ["", "x"]]))

    def test_a_failed_model_falls_back_and_logs_no_sample(self):
        err = io.StringIO()
        llm = ScriptedLLM(error=LLMError("model call failed: Kerekes Ilona"))
        with contextlib.redirect_stderr(err):
            draft = sl.learn(self.profile, self.raw, "k.csv", llm=llm)
        self.assertEqual("failed", draft["model"])
        self.assertEqual("person", roles(draft)["Kapcsolattartó neve"][0])
        self.assertIn("LLMError", err.getvalue())
        for cell in SECRET_CELLS:
            self.assertNotIn(cell, err.getvalue())


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.profile = domain_profile.load("bv")
        self.raw = csv_bytes(HEADER, ROWS)
        self.draft = sl.learn(self.profile, self.raw, "k.csv")

    def test_a_yes_no_column_is_never_suggested_as_the_delete_mark(self):
        header = ["Azonosító", "Név", "Lezárva"]
        rows = [["T-%d" % n, "Sas Tibor", "igen" if n else "nem"] for n in range(120)]
        raw = csv_bytes(header, rows)
        answer = {"columns": [{"column": "Azonosító", "role": "record_id"},
                              {"column": "Név", "role": "person"},
                              {"column": "Lezárva", "role": "deleted"}], "relations": []}
        llm = ScriptedLLM(answer)
        for model in (None, llm):
            draft = sl.learn(self.profile, raw, "t.csv", llm=model)
            self.assertNotIn("deleted", {c["role"] for c in draft["columns"]})
            closed = next(c for c in draft["columns"] if c["column"] == "Lezárva")
            self.assertEqual(119, closed["deleted_rows"])
        self.assertNotIn("deleted", json.dumps(sl._learn_schema(self.profile)["properties"]
                                               ["columns"]["items"]["properties"]["role"]))
        for role in ("Törölve", "Deleted", "Gelöscht", "Slettet"):
            self.assertNotEqual("deleted", sl.rule_roles([role], ["text"])[0])

    def test_the_user_may_still_choose_the_delete_mark(self):
        header = ["Azonosító", "Név", "Lezárva"]
        rows = [["T-%d" % n, "Sas Tibor", "igen" if n else "nem"] for n in range(120)]
        draft = sl.learn(self.profile, csv_bytes(header, rows), "t.csv")
        for c in draft["columns"]:
            if c["column"] == "Lezárva":
                c["role"] = "deleted"
        _, source = sl.apply_draft(self.profile, draft, "Tickets")
        self.assertEqual("Lezárva", source["deleted"]["column"])
        head, body = structured_import.read_table(csv_bytes(header, rows), "t.csv")
        plan = structured_import.plan_import(self.profile, source, head, body, None)
        self.assertEqual((120, 119), (plan.rows, plan.deleted_rows))

    def test_the_accepted_draft_is_a_validated_source_that_imports(self):
        for c in self.draft["columns"]:
            if c["column"] == "Törölve":
                c["role"] = "deleted"  # chosen by hand: it is never suggested
        profile, source = sl.apply_draft(self.profile, self.draft, "Kapcsolattartók 2026")
        self.assertEqual(self.profile["version"] + 1, profile["version"])
        self.assertEqual(profile, domain_profile.validate(copy.deepcopy(profile)))
        self.assertEqual(("kapcsolattartok_2026", ["Sorszám"]), (source["id"], source["record_id"]))
        contact = next(e for e in source["entities"] if e["subtype"] == "contact")
        self.assertTrue(contact["person_key"])
        self.assertEqual(["Megjegyzés"], source["text_columns"])
        self.assertEqual("Törölve", source["deleted"]["column"])
        header, rows = structured_import.read_table(self.raw, "k.csv")
        plan = structured_import.plan_import(profile, source, header, rows, b"s" * 32)
        self.assertEqual((2, 0, 2), (len(plan.records), plan.problem_count, plan.person_keys))
        rec = plan.records["K-1"]
        self.assertEqual({"CONTACT_OF", "USES", "RESIDES_AT"},
                         {r["type"] for r in rec.relations})
        contact_of = next(r for r in rec.relations if r["type"] == "CONTACT_OF")
        self.assertEqual(("contact", "inmate", "2026-01-01", "anyja"),
                         (contact_of["from"], contact_of["to"], contact_of["start"],
                          contact_of["label"]))
        # Another source from the same name gets its own id.
        again, second = sl.apply_draft(profile, self.draft, "Kapcsolattartók 2026")
        self.assertEqual("kapcsolattartok_2026_2", second["id"])

    def test_dates_no_relation_reads_stay_in_the_text(self):
        draft = dict(self.draft, relations=[])
        _, source = sl.apply_draft(self.profile, draft, "K")
        self.assertEqual(["Kapcsolat jellege", "Engedély kezdete", "Engedély vége",
                          "Megjegyzés"], source["text_columns"])

    def test_empty_header_cells_are_no_columns(self):
        # A trailing separator (and a blank header cell) is common in exports.
        header = HEADER[:3] + [""] + HEADER[3:] + [""]
        rows = [r[:3] + [""] + r[3:] + [""] for r in ROWS]
        draft = sl.learn(self.profile, csv_bytes(header, rows), "k.csv")
        self.assertEqual(HEADER, [c["column"] for c in draft["columns"]])
        _, source = sl.apply_draft(self.profile, draft, "K")
        self.assertEqual(["Sorszám"], source["record_id"])

    def test_a_draft_that_makes_no_valid_source_is_refused(self):
        def change(column, **kw):
            d = copy.deepcopy(self.draft)
            next(c for c in d["columns"] if c["column"] == column).update(kw)
            return d
        bad = [
            change("Sorszám", role="ignore"),  # no record id
            change("Születési hely", of=""),  # two persons: whose?
            change("Születési hely", of="Mobil"),  # not a person
            change("Fogvatartott neve", subtype="cell"),
            change("Lakcím", relation="USES"),  # a person does not use an address
            change("Kapcsolattartó neve", role="nonsense"),
            dict(self.draft, relations=[{"type": "CONTACT_OF", "from": "Mobil",
                                         "to": "Fogvatartott neve"}]),
            dict(self.draft, relations=[{"type": "PROVIDED_INFO", "from": "Kapcsolattartó neve",
                                         "to": "Fogvatartott neve"}]),  # protected
            dict(self.draft, relations=[dict(self.draft["relations"][0], start="Mobil")]),
        ]
        for i, draft in enumerate(bad):
            with self.assertRaises(domain_profile.ProfileError, msg=i):
                sl.apply_draft(self.profile, draft, "K")
        with self.assertRaises(domain_profile.ProfileError):
            sl.apply_draft(self.profile, self.draft, "  ")


class AliasTest(unittest.TestCase):
    def setUp(self):
        self.profile = domain_profile.load("bv")
        self.source = next(s for s in self.profile["structured_sources"] if s["id"] == "contacts")

    def export(self, renamed):
        columns = sorted(structured_import.source_columns(self.source))
        header = [renamed.get(c, c) for c in columns]
        rows = [["R-1" if c == "Rekordazonosító" else "Kiss Anna" if c.endswith("neve")
                 else "01" if c == "Intézet kód" else "" for c in columns]]
        return header, csv_bytes(header, rows)

    def test_a_renamed_column_is_matched_once_recorded(self):
        header, raw = self.export({"Rekordazonosító": "Azonosító", "Telefonszám": "Mobil"})
        fit = {f["id"]: f for f in sl.inspect(self.profile, raw, "k.csv")["sources"]}
        self.assertEqual(("none", ["Rekordazonosító"], ["Azonosító", "Mobil"]),
                         (fit["contacts"]["fit"], fit["contacts"]["missing_required"],
                          sorted(fit["contacts"]["unused"])))
        self.assertIsNone(sl.inspect(self.profile, raw, "k.csv")["best"])
        profile, changes = sl.apply_aliases(self.profile, "contacts",
                                            {"Rekordazonosító": "Azonosító",
                                             "Telefonszám": "Mobil"})
        self.assertEqual(2, len(changes))
        out = sl.inspect(profile, raw, "k.csv")
        fit = {f["id"]: f for f in out["sources"]}
        self.assertEqual(("contacts", "full", ["Rekordazonosító", "Telefonszám"]),
                         (out["best"], fit["contacts"]["fit"], fit["contacts"]["aliased"]))
        source = next(s for s in profile["structured_sources"] if s["id"] == "contacts")
        h, rows = structured_import.read_table(raw, "k.csv", None,
                                               structured_import.expected_columns(source))
        renamed = structured_import.plan_import(profile, source, h, rows, None)
        orig_header, orig_raw = self.export({})
        h, rows = structured_import.read_table(orig_raw, "k.csv")
        original = structured_import.plan_import(profile, source, h, rows, None)
        # The record reads the same: the text names the columns as the profile does.
        self.assertEqual(original.records["R-1"].text, renamed.records["R-1"].text)
        with self.assertRaises(domain_profile.ProfileError):
            sl.apply_aliases(profile, "contacts", {"Rekordazonosító": "azonosító"})  # known

    def test_a_header_spelt_otherwise_keeps_the_files_spelling(self):
        # Matched without an alias (case, accents): the record text stays as before.
        header, raw = self.export({"Kapcsolattartó neve": "KAPCSOLATTARTO NEVE"})
        h, rows = structured_import.read_table(raw, "k.csv")
        plan = structured_import.plan_import(self.profile, self.source, h, rows, None)
        self.assertIn("KAPCSOLATTARTO NEVE: Kiss Anna", plan.records["R-1"].text)

    def test_aliases_are_validated_strictly(self):
        raw = json.loads(json.dumps(self.profile))
        src = next(s for s in raw["structured_sources"] if s["id"] == "contacts")
        for aliases in ({"Nincs ilyen": ["X"]},  # not a column of the source
                        {"Telefonszám": ["E-mail"]},  # another column of the source
                        {"Telefonszám": ["Mobil"], "E-mail": ["mobil"]},  # two columns
                        {"Telefonszám": []}, {"Telefonszám": "Mobil"}):
            src["column_aliases"] = aliases
            with self.assertRaises(domain_profile.ProfileError, msg=aliases):
                domain_profile.validate(raw)
        src["column_aliases"] = {"telefonszám": ["Mobil"]}
        valid = domain_profile.validate(raw)
        source = next(s for s in valid["structured_sources"] if s["id"] == "contacts")
        self.assertEqual({"Telefonszám": ["Mobil"]}, source["column_aliases"])
        self.assertEqual(valid, domain_profile.validate(copy.deepcopy(valid)))


class ServiceTest(unittest.TestCase):
    """learn -> apply -> profile/set -> import over the service's handlers."""

    def test_a_learnt_source_is_saved_as_a_new_version_and_imports(self):
        from ingest_jobs import IngestWorker
        from ingest_jobs_test import FakeLLM

        state = service.State(MemoryGraphStore(), domain_profile.load("bv"))
        state.worker = IngestWorker(state, FakeLLM())
        file = {"filename": "k.csv",
                "content_b64": base64.b64encode(csv_bytes(HEADER, ROWS)).decode("ascii")}
        out = service.handle_post(state, "/import/inspect", file)
        self.assertEqual((None, HEADER), (out["best"], out["header"]))
        draft = service.handle_post(state, "/import/learn", dict(file, model=False))
        self.assertEqual("off", draft["model"])
        applied = service.handle_post(state, "/import/learn/apply",
                                      {"draft": draft, "name": "Kapcsolattartók"})
        self.assertEqual(state.profile["version"] + 1, applied["profile"]["version"])
        with self.assertRaises(service.HttpError) as bad:
            service.handle_post(state, "/import/learn/apply", {"draft": {}, "name": "x"})
        self.assertEqual(400, bad.exception.status)
        tag = domain_profile.profile_tag(state.profile)
        saved = service.handle_post(state, "/profile/set", {"profile": applied["profile"]})
        # A new source does not change how documents are extracted.
        self.assertEqual((False, tag), (saved["reprocess_required"],
                                        domain_profile.profile_tag(state.profile)))
        self.assertIn(applied["source"]["id"], [s["id"] for s in service.import_sources(
            state)["sources"]])
        res = service.handle_post(state, "/import/records", dict(
            file, source=applied["source"]["id"], as_of="2026-11-20", folder="/d/export",
            corpus_id="c1", wait=30))["import"]
        self.assertEqual(("done", 2), (res["status"], res["stats"]["created"]))
        out = service.handle_post(state, "/import/inspect", file)
        self.assertEqual(applied["source"]["id"], out["best"])
        with self.assertRaises(service.HttpError):
            service.handle_post(state, "/import/aliases/apply",
                                {"source": "contacts", "aliases": {"Nincs": "X"}})


# AH12: a made-up motor claim register; two claimants with different names share a plate.
CLAIM_HEADER = ["Kár azonosító", "Károsult neve", "Okozó neve", "Rendszám", "Bankszámlaszám",
                "Kár dátuma"]
CLAIM_ROWS = [
    ["K-1", "Kerekes Ákos", "Fodor Benedek", "PLM-540", "11773016-20469318", "2026-03-01"],
    ["K-2", "Bárány Csongor", "Sárközi Imre", "PLM-540", "11773016-20469318", "2026-03-05"],
]


class IdentifierRoleTest(unittest.TestCase):
    """A licence plate or a bank account is a node of its own; a number shared by
    people of different names never makes them one person (AH12)."""

    def setUp(self):
        from ingest_jobs import IngestWorker
        from ingest_jobs_test import FakeLLM
        import tempfile
        from unittest import mock

        # As on the box: with the salt a person named by a number gets an id from it.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        salt = os.path.join(tmp.name, "salt")
        with open(salt, "wb") as f:
            f.write(b"s" * 32)
        env = mock.patch.dict(os.environ, {"GRAPH_PERSON_KEY_SALT_FILE": salt})
        env.start()
        self.addCleanup(env.stop)
        self.state = service.State(MemoryGraphStore(), domain_profile.load("generic"))
        self.state.worker = IngestWorker(self.state, FakeLLM())

    def run_import(self, header, rows, change=None):
        file = {"filename": "karok.csv",
                "content_b64": base64.b64encode(csv_bytes(header, rows)).decode("ascii")}
        draft = service.handle_post(self.state, "/import/learn", dict(file, model=False))
        if change:
            change(draft)
        applied = service.handle_post(self.state, "/import/learn/apply",
                                      {"draft": draft, "name": "Kárbejelentések"})
        service.handle_post(self.state, "/profile/set", {"profile": applied["profile"]})
        res = service.handle_post(self.state, "/import/records", dict(
            file, source=applied["source"]["id"], as_of="2026-12-12", folder="/d/karok",
            corpus_id="c1", wait=30))["import"]
        self.assertEqual("done", res["status"])
        store = self.state.store
        active = [e for e in store.entities.values() if e.status == "active"]
        people = {e.id: e for e in active if e.type == "person"}
        names = sorted(sorted(m.text for m in store.mentions.values() if m.entity_id == pid)
                       for pid in people)
        return draft, active, names

    def test_plate_and_account_are_own_nodes_linked_to_the_people_of_the_row(self):
        draft, active, names = self.run_import(CLAIM_HEADER, CLAIM_ROWS)
        self.assertEqual(("vehicle", "", "", "USES"), roles(draft)["Rendszám"])
        self.assertEqual("bank_account", roles(draft)["Bankszámlaszám"][0])
        self.assertEqual([["Bárány Csongor"], ["Fodor Benedek"], ["Kerekes Ákos"],
                          ["Sárközi Imre"]], names)
        ids = sorted(e.id for e in active if e.type == "identifier")
        self.assertEqual(["id:iban:11773016-20469318", "id:other:plm-540"], ids)
        plate_links = {r.a for r in self.state.store.relations.values()
                       if r.b == "id:other:plm-540" and r.type == "USES"}
        self.assertEqual(4, len(plate_links))

    def test_a_shared_plate_mapped_as_registry_number_merges_nobody(self):
        header = ["Kár azonosító", "Károsult neve", "Rendszám"]
        rows = [["K-1", "Kerekes Ákos", "PLM-540"], ["K-2", "Bárány Csongor", "PLM-540"],
                ["K-3", "Sárközi Imre", "ABC-123"], ["K-4", "Fodor Benedek", "ABC-123"],
                ["K-5", "Kerekes Ákos", "PLM-540"]]

        def as_registry(draft):
            next(c for c in draft["columns"] if c["column"] == "Rendszám").update(
                role="registry_number", of="Károsult neve")
        _, _, names = self.run_import(header, rows, as_registry)
        self.assertEqual([["Bárány Csongor"], ["Fodor Benedek"], ["Kerekes Ákos", "Kerekes Ákos"],
                          ["Sárközi Imre"]], names)
        # The shared number is a lead for a human, not a merge.
        self.assertTrue(any("different name" in item["reason"]
                            for item in self.state.worker.resolver.review))

    def test_a_refused_draft_names_its_mistake_and_column(self):
        file = {"filename": "karok.csv", "content_b64": base64.b64encode(
            csv_bytes(CLAIM_HEADER, CLAIM_ROWS)).decode("ascii")}
        draft = service.handle_post(self.state, "/import/learn", dict(file, model=False))

        def refused(**changes):
            d = copy.deepcopy(draft)
            for column, kw in changes.items():
                next(c for c in d["columns"] if c["column"] == column).update(kw)
            with self.assertRaises(service.HttpError) as bad:
                service.handle_post(self.state, "/import/learn/apply",
                                    {"draft": d, "name": "K"})
            return bad.exception.status, bad.exception.extra
        self.assertEqual((400, {"code": "choose_person", "column": "Rendszám"}), refused(
            Rendszám={"role": "registry_number", "of": ""}))
        self.assertEqual((400, {"code": "attribute_twice", "column": "Bankszámlaszám"}), refused(
            Rendszám={"role": "registry_number", "of": "Károsult neve"},
            Bankszámlaszám={"role": "registry_number", "of": "Károsult neve"}))


# 52/10 (AJ10): a made-up fault ticket register; the model maps the maintainer as the
# person and leaves the fault code and the downtime out of the mapping.
TICKET_HEADER = ["Jegy", "Dátum", "Gép", "Hibakód", "Karbantartó", "Beszállító", "Lot",
                 "Állásidő (perc)"]
TICKET_ROWS = [
    ["HJ-001", "2026-09-01", "Sor 1 / G01", "E12", "Kovács Béla", "Alfa Kft.", "L001", "45"],
    ["HJ-002", "2026-09-05", "Sor 1 / G01", "E12", "Szabó Ede", "Alfa Kft.", "L002", "30"],
    ["HJ-003", "2026-09-06", "Sor 2 / G04", "E07", "Kovács Béla", "", "", "15"],
]
TICKET_ROLES = {"Jegy": "record_id", "Dátum": "start_date", "Gép": "other_identifier",
                "Hibakód": "ignore", "Karbantartó": "person", "Beszállító": "other_identifier",
                "Lot": "other_identifier", "Állásidő (perc)": "ignore"}


class RecordRowsTest(unittest.TestCase):
    """The records keep their whole open row; /query/records lists them for the
    caller, so a question over the register is computed on the rows (52/10)."""

    def setUp(self):
        from ingest_jobs import IngestWorker
        from ingest_jobs_test import FakeLLM

        self.state = service.State(MemoryGraphStore(), domain_profile.load("generic"))
        self.state.worker = IngestWorker(self.state, FakeLLM())
        self.file = {"filename": "hibajegyek.csv", "content_b64": base64.b64encode(
            csv_bytes(TICKET_HEADER, TICKET_ROWS)).decode("ascii")}
        draft = service.handle_post(self.state, "/import/learn", dict(self.file, model=False))
        for c in draft["columns"]:
            c.update(role=TICKET_ROLES[c["column"]], of="")
            if c["role"] == "other_identifier":
                c["relation"] = "USES"
        draft["relations"] = []
        applied = service.handle_post(self.state, "/import/learn/apply",
                                      {"draft": draft, "name": "Hibajegyek"})
        service.handle_post(self.state, "/profile/set", {"profile": applied["profile"]})
        self.source = applied["source"]["id"]

    def run_import(self, acl=None):
        body = dict(self.file, source=self.source, as_of="2026-12-13", folder="/d/gyartas",
                    corpus_id="c1", wait=30)
        if acl is not None:
            body["acl"] = acl
        res = service.handle_post(self.state, "/import/records", body)["import"]
        self.assertEqual("done", res["status"])
        return res["stats"]

    def records(self, who=None, **body):
        who = who or {"principals": ["user:x"], "clearance": 0, "membership_known": True,
                      "default_classification": 0}
        return service.handle_post(self.state, "/query/records",
                                   dict(body, corpus_ids=["c1"], access=who))

    def test_every_open_column_of_the_row_is_kept_and_listed(self):
        self.run_import()
        [src] = self.records()["sources"]
        self.assertEqual((self.source, "Hibajegyek", ["Jegy"], 3, 0),
                         (src["id"], src["title"], src["key_columns"], src["count"],
                          src["from_text"]))
        self.assertEqual(TICKET_HEADER, src["columns"])
        rows = sorted(r["values"] for r in src["rows"])
        self.assertEqual(sorted(TICKET_ROWS), rows)
        self.assertTrue(all(r["path"].startswith("/d/gyartas/~records/") for r in src["rows"]))
        self.assertEqual(["/d/gyartas"], src["folders"])
        names = self.records(rows=False)["sources"][0]
        self.assertNotIn("rows", names)
        self.assertEqual((3, TICKET_HEADER), (names["count"], names["columns"]))

    def test_a_caller_the_folder_rule_does_not_admit_sees_no_row(self):
        self.run_import(acl={"allow": ["group:gyartas"], "restricted": True,
                             "classification": 0})
        self.assertEqual([], self.records()["sources"])
        member = {"principals": ["user:x", "group:gyartas"], "clearance": 0,
                  "membership_known": True, "default_classification": 0}
        self.assertEqual(3, self.records(member)["sources"][0]["count"])
        self.assertEqual([], service.handle_post(self.state, "/query/records", dict(
            corpus_ids=[], access=member))["sources"])

    def test_a_source_without_the_table_switch_keeps_no_row_and_lists_none(self):
        profile = copy.deepcopy(self.state.profile)
        profile["version"] += 1
        next(s for s in profile["structured_sources"] if s["id"] == self.source)["table"] = False
        service.handle_post(self.state, "/profile/set", {"profile": profile})
        self.assertEqual(3, self.run_import()["created"])
        self.assertTrue(all(d.values is None for d in self.state.store.documents.values()))
        self.assertEqual([], self.records()["sources"])
        self.assertEqual(3, self.run_import()["unchanged"])

    def test_a_record_kept_before_its_row_is_read_from_its_text_until_imported_again(self):
        self.run_import()
        for doc in self.state.store.documents.values():
            doc.values = None  # as an import of an earlier version left it
        [src] = self.records()["sources"]
        self.assertEqual(3, src["from_text"])
        self.assertNotIn("Hibakód", src["columns"])  # not mapped: not in the text
        self.assertIn(["2026-09-01", "Sor 1 / G01", "Kovács Béla", "Alfa Kft.", "L001"],
                      [r["values"] for r in src["rows"]])
        self.assertEqual(["Dátum", "Gép", "Karbantartó", "Beszállító", "Lot"], src["columns"])
        stats = self.run_import()
        self.assertEqual(3, stats["updated"])
        [src] = self.records()["sources"]
        self.assertEqual((0, TICKET_HEADER), (src["from_text"], src["columns"]))
        self.assertEqual(0, self.run_import()["updated"])

    def test_the_revision_names_the_data_read_and_every_write_ends_it(self):
        self.run_import()
        first = self.records(rows=False)
        self.assertTrue(first["revision"])
        self.assertEqual(first["revision"], self.records()["revision"])
        # the summary of every chat question comes from the kept one at that revision
        with mock.patch.object(service.structured_import, "record_rows",
                               side_effect=AssertionError("read again")):
            self.assertEqual(first["sources"], self.records(rows=False)["sources"])
        [doc_id] = list(self.state.store.documents)[:1]
        self.state.store.set_acl(doc_id, {"allow": ["group:other"], "restricted": True,
                                          "classification": 0})
        after_acl = self.records(rows=False)
        self.assertNotEqual(first["revision"], after_acl["revision"])
        self.assertEqual(2, after_acl["sources"][0]["count"])
        self.state.store.drop_document(doc_id)
        self.assertNotEqual(after_acl["revision"], self.records(rows=False)["revision"])

    def test_a_write_while_the_rows_are_read_leaves_them_without_a_revision(self):
        self.run_import()
        real = service.structured_import.record_rows

        def read_while_writing(*args, **kwargs):
            out = real(*args, **kwargs)
            self.state.store.drop_document(next(iter(self.state.store.documents)))
            return out
        with mock.patch.object(service.structured_import, "record_rows",
                               side_effect=read_while_writing):
            self.assertIsNone(self.records(rows=False)["revision"])
            self.assertIsNone(self.records()["revision"])
        self.assertEqual(1, self.records(rows=False)["sources"][0]["count"])

    def test_a_store_that_counts_no_writes_gives_no_revision(self):
        self.run_import()
        with mock.patch.object(self.state.store, "revision", None):
            self.assertIsNone(self.records(rows=False)["revision"])
            self.assertIsNone(self.records(rows=False)["revision"])


if __name__ == "__main__":
    unittest.main()
