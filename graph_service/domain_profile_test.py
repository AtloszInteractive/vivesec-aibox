import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import domain_profile  # noqa: E402


class ProfileTest(unittest.TestCase):
    def test_bundled_templates_are_valid(self):
        ids = [t["id"] for t in domain_profile.templates()]
        self.assertEqual(["bv", "generic", "manufacturing"], ids)

    def test_builtin_relations_are_always_present(self):
        p = domain_profile.load("bv")
        ids = {r["id"] for r in p["relation_types"]}
        self.assertTrue({"RELATED_TO", "CO_MENTIONED", "VISITED", "PLACED_IN"} <= ids)

    def test_every_label_has_all_four_languages(self):
        for t in domain_profile.templates():
            p = domain_profile.load(t["id"])
            labels = [p["name"]] + [x["label"] for k in ("entity_subtypes", "identifier_patterns",
                                                         "relation_types") for x in p[k]]
            for label in labels:
                self.assertEqual({"en", "hu", "da", "de"}, set(label), label)

    def _raw(self):
        import json
        with open(os.path.join(domain_profile.PROFILES_DIR, "bv.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_unknown_key_is_rejected(self):
        raw = self._raw()
        raw["relation_type"] = []
        with self.assertRaises(domain_profile.ProfileError):
            domain_profile.validate(raw)

    def test_bad_regex_is_rejected(self):
        raw = self._raw()
        raw["identifier_patterns"][0]["regex"] = "([unclosed"
        with self.assertRaises(domain_profile.ProfileError):
            domain_profile.validate(raw)

    def test_pattern_must_target_an_identifier_subtype(self):
        raw = self._raw()
        raw["identifier_patterns"][0]["subtype"] = "inmate"
        with self.assertRaises(domain_profile.ProfileError):
            domain_profile.validate(raw)

    def test_builtin_relation_cannot_be_overridden(self):
        raw = self._raw()
        raw["relation_types"].append({"id": "RELATED_TO", "label": {"en": "x"},
                                      "from": ["person"], "to": ["person"]})
        with self.assertRaises(domain_profile.ProfileError):
            domain_profile.validate(raw)

    def test_thresholds_must_be_ordered(self):
        raw = copy.deepcopy(self._raw())
        raw["resolution"]["person"]["review"] = 0.99
        with self.assertRaises(domain_profile.ProfileError):
            domain_profile.validate(raw)

    def test_relation_subtypes_say_who_acts(self):
        visit = next(r for r in domain_profile.load("bv")["relation_types"]
                     if r["id"] == "VISITED")
        self.assertEqual((["visitor"], ["inmate"]), (visit["from_subtypes"], visit["to_subtypes"]))
        flip = domain_profile.reversed_by_subtypes
        self.assertTrue(flip(visit, "inmate", "visitor"))
        self.assertFalse(flip(visit, "visitor", "inmate"))
        self.assertTrue(flip(visit, "", "visitor"))  # the visitor is the one who visits
        self.assertFalse(flip(visit, "", ""))  # nothing to go by: kept
        self.assertFalse(flip(visit, "staff", "staff"))  # fits neither way: kept
        self.assertFalse(flip({"id": "MET"}, "inmate", "visitor"))
        self.assertIn("person (visitor) -> person (inmate)", domain_profile.relation_line(visit))
        for bad in (["ghost"], ["cell"], [], "visitor"):
            raw = self._raw()
            raw["relation_types"] = [dict(visit, from_subtypes=bad)]
            with self.assertRaises(domain_profile.ProfileError):
                domain_profile.validate(raw)

    def test_validation_is_idempotent(self):
        p = domain_profile.load("bv")
        self.assertEqual(p, domain_profile.validate(copy.deepcopy(p)))

    def test_changed_builtin_in_saved_profile_is_rejected(self):
        p = domain_profile.load("bv")
        p["relation_types"][0]["presence"] = True
        with self.assertRaises(domain_profile.ProfileError):
            domain_profile.validate(p)

    def test_patterns_find_hungarian_identifiers(self):
        import re
        p = {x["id"]: x for x in domain_profile.load("bv")["identifier_patterns"]}
        text = "Hívta a +36 30 123 4567 és a 06-20-555-1234 számot; ABC-123 és AA BC-123; 123456AB."
        phones = re.findall(p["phone_hu"]["regex"], text)
        self.assertEqual(["+36 30 123 4567", "06-20-555-1234"], phones)
        self.assertEqual(["+36301234567", "+36205551234"],
                         [domain_profile.normalize_value(x, "phone_hu") for x in phones])
        self.assertEqual(["ABC-123", "AA BC-123"], re.findall(p["plate_hu"]["regex"], text))
        self.assertEqual(["123456AB"], re.findall(p["id_card_hu"]["regex"], text))

    def test_document_numbers_of_both_bv_systems(self):
        # BV (2026-11-13): Főnix "year/number[/sub-number]", ODIN "R-2020/10"; one
        # document may carry two numbers (Főnix and Robotzsaru).
        import re
        p = {x["id"]: x for x in domain_profile.load("bv")["identifier_patterns"]}
        self.assertEqual(["case_number", "case_number"],
                         [p["case_number"]["subtype"], p["fonix_number"]["subtype"]])
        text = ("Iktatószám: 2026/123/4. Előzmény: 2025/88, ODIN: R-2020/10, J-2025/6545; "
                "nem iratszám: 2026/123/4/5, 06-20/555-1234, 1/2 adag, 12026/1, "
                "(EU) 2016/679 rendelet, 2016/680/EU irányelv, 2024/03/15, 2022/2023-as év.")
        self.assertEqual(["2026/123/4", "2025/88"], re.findall(p["fonix_number"]["regex"], text))
        self.assertEqual(["R-2020/10", "J-2025/6545"],
                         re.findall(p["case_number"]["regex"], text))


class UiBlockTest(unittest.TestCase):
    """E33: the industry's UI texts live in the profile's optional `ui` block."""

    def _raw(self, name="bv"):
        import json
        with open(os.path.join(domain_profile.PROFILES_DIR, name + ".json"), encoding="utf-8") as f:
            return json.load(f)

    def test_every_template_text_has_all_four_languages_and_known_needs(self):
        for t in domain_profile.templates():
            p = domain_profile.load(t["id"])
            ui = p["ui"]
            rel_ids = {r["id"] for r in p["relation_types"]}
            texts = [ui[k] for k in domain_profile.UI_TEXTS if k in ui]
            for s in ui["starters"]:
                texts += [s["label"], s["template"]]
                self.assertLessEqual(set(s["needs"]), rel_ids, s["id"])
            self.assertTrue(ui["starters"], t["id"])
            for text in texts:
                self.assertEqual({"en", "hu", "da", "de"}, set(text), text)

    def test_bv_keeps_its_wording(self):
        ui = domain_profile.load("bv")["ui"]
        self.assertEqual("Kapcsolatok", ui["graph_label"]["hu"])
        self.assertEqual("Who was in the same cell at the same time as: ",
                         next(s for s in ui["starters"] if s["id"] == "shared_cell")
                         ["template"]["en"])
        self.assertEqual("pl. zárkában", ui["copresence_hint"]["hu"])
        # The neutral templates name no prison wording.
        for name in ("generic", "manufacturing"):
            text = str(domain_profile.load(name)["ui"]).casefold()
            for word in ("zárka", "cell", "inmate", "fogvatartott", "informant"):
                self.assertNotIn(word, text, name)

    def test_bad_ui_blocks_are_rejected(self):
        bad = [
            {"colour": "red"},
            {"graph_label": {"hu": "Kapcsolatok"}},
            {"graph_label": {"en": "x", "fr": "y"}},
            {"graph_label": {"en": "x" * 301}},
            {"starters": {}},
            {"starters": [{"id": "a", "label": {"en": "a"}, "template": {"en": "a"},
                           "needs": ["BRIBED"]}]},
            {"starters": [{"id": "a", "label": {"en": "a"}, "template": {"en": "a"}}] * 2},
            {"starters": [{"id": "A", "label": {"en": "a"}, "template": {"en": "a"}}]},
            {"starters": [{"id": "a", "label": {"en": "a"}}]},
            {"starters": [{"id": "a", "label": {"en": "a"}, "template": {"en": "a"},
                           "extra": 1}]},
        ]
        for ui in bad:
            raw = self._raw()
            raw["ui"] = ui
            with self.assertRaises(domain_profile.ProfileError, msg=ui):
                domain_profile.validate(raw)

    def test_the_ui_block_is_not_an_extraction_rule(self):
        p = domain_profile.load("bv")
        bare = {k: v for k, v in p.items() if k != "ui"}
        self.assertEqual(domain_profile.extraction_rules(bare), domain_profile.extraction_rules(p))
        self.assertEqual(p["version"], domain_profile.extraction_version(bare, dict(p)))
        self.assertEqual(p, domain_profile.validate(copy.deepcopy(p)))

    def test_a_saved_profile_without_ui_takes_its_templates(self):
        p = domain_profile.load("bv")
        saved = {k: v for k, v in p.items() if k != "ui"}
        self.assertEqual(p["ui"], domain_profile.with_template_ui(saved)["ui"])
        # A relation type the saved profile dropped takes its questions with it.
        fewer = dict(saved, relation_types=[r for r in saved["relation_types"]
                                            if r["id"] != "VISITED"])
        ids = [s["id"] for s in domain_profile.with_template_ui(fewer)["ui"]["starters"]]
        self.assertNotIn("visitors_period", ids)
        self.assertIn("shared_cell", ids)
        # An explicit block stays, even an empty one; an unknown id has no template.
        self.assertEqual({}, domain_profile.with_template_ui(dict(saved, ui={}))["ui"])
        self.assertNotIn("ui", domain_profile.with_template_ui(dict(saved, id="custom")))
        self.assertNotIn("ui", domain_profile.with_template_ui(dict(saved, id="../bv")))

    def test_ranking_and_subjects_are_opt_in_and_checked(self):
        # E34: the BV profile keeps its fixed order; the neutral ones rank.
        self.assertNotIn("rank_starters", domain_profile.load("bv")["ui"])
        for name in ("generic", "manufacturing"):
            ui = domain_profile.load(name)["ui"]
            self.assertIs(True, ui["rank_starters"], name)
            self.assertTrue(any(s.get("subject") for s in ui["starters"]), name)
        self.assertFalse(any("subject" in s for s in domain_profile.load("bv")["ui"]["starters"]))
        for ui in ({"rank_starters": "yes"},
                   {"starters": [{"id": "a", "label": {"en": "a"}, "template": {"en": "a"},
                                  "subject": "spaceship"}]}):
            raw = self._raw()
            raw["ui"] = ui
            with self.assertRaises(domain_profile.ProfileError, msg=ui):
                domain_profile.validate(raw)
        raw = self._raw()
        raw["ui"] = {"starters": [{"id": "a", "label": {"en": "a"}, "template": {"en": "a"},
                                   "subject": "inmate"},
                                  {"id": "b", "label": {"en": "b"}, "template": {"en": "b"},
                                   "subject": "person"}]}
        self.assertEqual(["inmate", "person"],
                         [s["subject"] for s in domain_profile.validate(raw)["ui"]["starters"]])

    def test_a_saved_ui_block_takes_the_later_keys_of_its_template(self):
        p = domain_profile.load("generic")
        older = dict(p, ui={k: v for k, v in p["ui"].items() if k != "rank_starters"})
        self.assertIs(True, domain_profile.with_template_ui(older)["ui"]["rank_starters"])
        # An explicit choice stays.
        off = dict(p, ui=dict(p["ui"], rank_starters=False))
        self.assertIs(False, domain_profile.with_template_ui(off)["ui"]["rank_starters"])
        # E34 F4: a BV profile saved with an E33 block keeps planning as before.
        bv = domain_profile.load("bv")
        e33 = dict(bv, ui={k: v for k, v in bv["ui"].items()
                           if k not in ("planner_examples", "copresence_subtypes")})
        self.assertEqual(bv["ui"], domain_profile.with_template_ui(e33)["ui"])
        # A kind the saved profile dropped leaves the lent list.
        fewer = dict(e33, entity_subtypes=[s for s in bv["entity_subtypes"]
                                           if s["id"] != "inmate"])
        self.assertEqual([], domain_profile.with_template_ui(fewer)["ui"]["copresence_subtypes"])

    def test_planner_examples_and_copresence_kinds_are_checked(self):
        bv = domain_profile.load("bv")["ui"]
        self.assertEqual(set(domain_profile.PLANNER_EXAMPLE_KEYS), set(bv["planner_examples"]))
        self.assertEqual(["inmate"], bv["copresence_subtypes"])
        for name in ("generic", "manufacturing"):
            ui = domain_profile.load(name)["ui"]
            self.assertNotIn("copresence_subtypes", ui)
            text = json.dumps(ui["planner_examples"]).casefold()
            for word in ("inmate", "cell", "visit"):
                self.assertNotIn(word, text, name)
        for ui in ({"planner_examples": []}, {"planner_examples": {"secret_key": "x"}},
                   {"planner_examples": {"two_part": "line one\nline two"}},
                   {"planner_examples": {"two_part": "x" * 601}},
                   {"planner_examples": {"two_part": 3}},
                   {"copresence_subtypes": "inmate"}, {"copresence_subtypes": ["warden"]}):
            raw = self._raw()
            raw["ui"] = ui
            with self.assertRaises(domain_profile.ProfileError, msg=ui) as caught:
                domain_profile.validate(raw)
            self.assertTrue(domain_profile.error_field(str(caught.exception)).startswith("ui."))
        raw = self._raw()
        raw["ui"] = {"planner_examples": {"two_part": "  ", "count_period": "visits a month"},
                     "copresence_subtypes": ["person", "inmate", "person"]}
        ui = domain_profile.validate(raw)["ui"]
        self.assertEqual({"count_period": "visits a month"}, ui["planner_examples"])
        self.assertEqual(["person", "inmate"], ui["copresence_subtypes"])

    def test_a_validation_message_names_its_field(self):
        cases = {
            "relation_types[3].label needs at least an English text": "relation_types[3].label",
            "entity_subtypes[0].within must list other place": "entity_subtypes[0].within",
            "identifier_patterns[1].regex: missing )": "identifier_patterns[1].regex",
            "ui.starters[2].needs must list at most 5": "ui.starters[2].needs",
            "profile.id must be a lowercase identifier": "id",
            "profile.label needs at least an English text": "name",
            "cooccurrence needs window in": "cooccurrence",
            "profile: unknown keys ['x']": None,
            "something else entirely": None,
        }
        for message, field in cases.items():
            self.assertEqual(field, domain_profile.error_field(message), message)
        # The real messages, end to end.
        raw = self._raw()
        raw["relation_types"][4]["from"] = []
        with self.assertRaises(domain_profile.ProfileError) as caught:
            domain_profile.validate(raw)
        self.assertEqual("relation_types[4].from", domain_profile.error_field(str(caught.exception)))
        raw = self._raw()
        raw["name"] = {"hu": "x"}
        with self.assertRaises(domain_profile.ProfileError) as caught:
            domain_profile.validate(raw)
        self.assertEqual("name", domain_profile.error_field(str(caught.exception)))


if __name__ == "__main__":
    unittest.main()
