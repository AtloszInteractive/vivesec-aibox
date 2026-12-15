"""Tests of name_anchor: a name the model misspells is set back to the user's and the
sources' spelling ("Sava György" for "Száva György"), in the plan, the rewritten search
question and the answer."""
import json
import unittest
from unittest.mock import patch

import llm
import name_anchor
import orchestrator


def ref(*texts, names_only=False):
    return name_anchor.Reference(texts, names_only=names_only)


class AnchorTest(unittest.TestCase):

    def test_a_dropped_digraph_letter_is_set_back(self):
        reference = ref("Mit tudsz Száva Györgyről?")
        self.assertEqual(("Száva György", [("Sava", "Száva")]),
                         name_anchor.anchor("Sava György", reference, capitalized_only=False))

    def test_endings_on_either_side(self):
        # the answer's ending, the final vowel lengthened as in the answer
        self.assertEqual("Száváról nincs adat.",
                         name_anchor.anchor("Saváról nincs adat.", ref("Száva György ügye"))[0])
        # the user's ending, the planner's base form
        self.assertEqual("Száva", name_anchor.anchor(
            "Sava", ref("Keresem Szávát."), capitalized_only=False)[0])

    def test_written_and_other_names_stay(self):
        reference = ref("Kovács János és Száva György")
        for text in ("Kovács Jánossal", "Nagy Péter", "Szávát", "Györgyről"):
            self.assertEqual((text, []), name_anchor.anchor(text, reference))
        self.assertEqual([], name_anchor.anchor("János", ref("Jánossal"))[1])
        # the source's stem with another ending
        self.assertEqual([], name_anchor.anchor(
            "Információs Egységhez", ref("a Pénzügyi Információs Egységnek"))[1])

    def test_two_candidates_leave_the_word(self):
        self.assertEqual([], name_anchor.anchor("Sabó", ref("Szabó és Csabó"))[1])

    def test_only_digraph_and_doubled_letters(self):
        self.assertEqual("Zsolt", name_anchor.anchor("Solt", ref("Nagy Zsolt"))[0])
        self.assertEqual("Hollósnál", name_anchor.anchor("Holósnál", ref("Hollós Ádám"))[0])
        self.assertEqual("Gyöngyi", name_anchor.anchor("Göngyi", ref("Kiss Gyöngyi"))[0])
        for text, source in (("Kert", "Kelt"), ("Állíts", "Állítás"), ("Igen", "Igény"),
                             ("Megfelelő", "Megfelel"), ("HIPAA", "HIBAA")):
            self.assertEqual([], name_anchor.anchor(text, ref(source))[1], text)

    def test_lowercase_file_names_and_short_words_stay(self):
        reference = ref("Száva György")
        self.assertEqual([], name_anchor.anchor("a sava bővült", reference)[1])
        self.assertEqual([], name_anchor.anchor("lásd: Sava.docx", reference)[1])
        self.assertEqual([], name_anchor.anchor("Kiss", ref("Kis Anna"))[1])

    def test_names_only_keeps_common_words(self):
        reference = ref("A kapcsolt vállalkozás. Kapcsolt felek: Száva György.",
                        names_only=True)
        self.assertEqual([], name_anchor.anchor("Kapcsolat nincs.", reference)[1])
        self.assertEqual("Száva", name_anchor.anchor("Sava", reference)[0])

    def test_earlier_answers_are_no_reference(self):
        history = [{"role": "user", "content": "Ki az a Száva György?"},
                   {"role": "assistant", "content": "Sava Györgyről nincs információ."}]
        reference = name_anchor.Reference(name_anchor.user_texts("És a telefonja?", history))
        self.assertEqual("Száva György telefonja",
                         name_anchor.anchor("Sava György telefonja", reference)[0])


class WiringTest(unittest.TestCase):

    def test_plan_names_and_search_follow_the_message(self):
        reply = json.dumps({"action": "tools", "search": "Sava György kapcsolatai", "calls": [
            {"tool": "relations", "args": {"entity": "Sava György"}},
            {"tool": "connection", "args": {"a": "Sava György", "b": "Kovács János"}},
            {"tool": "investigate", "args": {"start": "Sava György", "levels": 2}},
            {"tool": "read_all", "args": {"terms": ["Sava"]}}]})
        with patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_chat", return_value=(reply, 0, 0)):
            plan = orchestrator.plan("Kik Száva György és Kovács János kapcsolatai?", [])
        self.assertEqual("Száva György kapcsolatai", plan["search"])
        args = [c["args"] for c in plan["calls"]]
        self.assertEqual("Száva György", args[0]["entity"])
        self.assertEqual(("Száva György", "Kovács János"), (args[1]["a"], args[1]["b"]))
        self.assertEqual("Száva György", args[2]["start"])
        self.assertEqual(["Száva"], args[3]["terms"])

    def test_condense_keeps_the_users_spelling(self):
        history = [{"role": "user", "content": "Ki az a Száva György?"},
                   {"role": "assistant", "content": "Nincs adat."}]
        with patch.object(llm, "CHAT", True), patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_chat", return_value=("Mi Sava György telefonszáma?", 0, 0)):
            self.assertEqual(("Mi Száva György telefonszáma?", False),
                             llm.condense("És a telefonszáma?", history))

    def test_answer_names_follow_the_sources(self):
        contexts = [{"text": "Száva György a Példa Kft. ügyvezetője.", "chunk_id": "c1"}]
        content, _, _, labels = llm._checked_answer(
            lambda extra: ("", 0, 0), "Hungarian", "Ki az a Száva György?", contexts, [],
            False, "Sava György a Példa Kft. ügyvezetője [#1].", 0, 0, False)
        self.assertIn("Száva György a Példa Kft.", content)
        self.assertIn(llm.NAME_ANCHORED_LABEL, labels)


if __name__ == "__main__":
    unittest.main()
