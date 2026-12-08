"""Test 8 (X18, X19): a question about the user's own organisation is answered from the
approved company profile, and a question about the user from their own profile, both
cited like a document (up to the caller's clearance; only the caller's own profile); a
task about the own organisation gets the profile as a text; the form of address the
user chose comes before the interface's. The RAG and the model are fakes: these tests
say nothing about a real model's answer."""
import unittest
from unittest.mock import patch

import company_profile as cp
import llm
import office_task
import user_profile as up
from store_http_test import ROOM, StandaloneHttpCase


def fact(field, value, level="public", label="", state="effective", **kw):
    return dict({"id": field + label, "group": "legal", "field": field, "label": label,
                 "value": value, "classification": level, "state": state}, **kw)


FACTS = [fact("name", "Fenyőliget Fémtechnika Kft."),
         fact("registry_number", "Cg. 03-09-776655"),
         fact("site", "6000 Kecskemét, Ipari park 7.", level="internal",
              label="Kecskeméti üzem"),
         fact("representation", "Fenyő Gábor", level="confidential"),
         fact("tax_number", "11111111-1-11", state="draft"),
         fact("seat", "Budapest", valid_to="2020-01-01")]


class FakeCompany:
    def __init__(self, facts):
        self._facts = facts

    def facts(self):
        if isinstance(self._facts, Exception):
            raise self._facts
        return list(self._facts)


class AskedTest(unittest.TestCase):
    def test_the_fields_a_question_asks_for(self):
        self.assertEqual(cp.asked_fields("Mi a cégünk neve és cégjegyzékszáma?"),
                         ["legal.name", "legal.registry_number"])
        self.assertEqual(cp.asked_fields("Hol van a telephelyünk?"), ["legal.site"])
        self.assertEqual(cp.asked_fields("Levél a cégünk nevében, aláírással."), [])

    def test_questions_about_the_own_organisation(self):
        names = cp.own_names(FACTS)
        self.assertEqual(names, ["Fenyőliget Fémtechnika Kft."])
        for question in ("Mi a cégünk neve és cégjegyzékszáma?", "Hol van a telephelyünk?",
                         "A cégprofilunk szerint mi a cégünk neve, cégjegyzékszáma és "
                         "telephelye?", "Írj levélvázlatot a cégünk nevében, aláírásban a "
                         "név, cégjegyzékszám és telephely.",
                         "What is our company's registration number?", "Where is our site?",
                         "Wie lautet die Adresse unseres Unternehmens?",
                         "Hvad er vores virksomheds CVR-nummer?",
                         "Mi a Fenyőliget Fémtechnika cégjegyzékszáma?"):
            with self.subTest(question=question):
                self.assertTrue(cp.asked(question, names))
        for question in ("Mi a Bérczi Lemezipari Kft. cégjegyzékszáma?",
                         "Mennyi a márciusi számlák összege?", "Foglald össze a szerződést.",
                         "Mi a cégünk stratégiája a következő évre?", ""):
            with self.subTest(question=question):
                self.assertFalse(cp.asked(question, names))

    def test_questions_about_the_user(self):
        for question in ("Ki vagyok én, és mi a felelősségi köröm?", "Mi a szerepköröm?",
                         "Who am I?", "What are my responsibilities?", "Wer bin ich?",
                         "Hvad er mit ansvar?"):
            with self.subTest(question=question):
                self.assertTrue(up.asked(question))
        for question in ("Ki a cég ügyvezetője?", "Who signed the contract?", ""):
            with self.subTest(question=question):
                self.assertFalse(up.asked(question))


class PassageTest(unittest.TestCase):
    def test_the_company_passage_keeps_the_fail_safe_rules(self):
        public = cp.profile_context(FACTS, None, "Hungarian", today="2026-12-06")
        self.assertEqual((public["origin"], public["source_path"], public["title"]),
                         ("company-profile", None, cp.SOURCE_TITLES["hu"]))
        self.assertIn("Fenyőliget Fémtechnika Kft.", public["text"])
        self.assertIn("Cg. 03-09-776655", public["text"])
        self.assertNotIn("Kecskemét", public["text"])  # internal
        inside = cp.profile_context(FACTS, 1, "hu", today="2026-12-06")["text"]
        self.assertIn("- Telephely (Kecskeméti üzem): 6000 Kecskemét, Ipari park 7.", inside)
        for hidden in ("Fenyő Gábor", "11111111", "Budapest"):  # confidential, draft, expired
            self.assertNotIn(hidden, inside)
        self.assertIsNone(cp.profile_context([FACTS[3]], 1, "hu", today="2026-12-06"))
        # Two effective names: the box does not choose.
        twice = cp.profile_context(FACTS + [fact("name", "Másik Kft.")], 0, "en",
                                   today="2026-12-06")["text"]
        self.assertNotIn("Kft.", twice)
        self.assertTrue(twice.startswith(cp.SOURCE_TITLES["en"]))

    def test_the_user_passage_says_only_who_they_are(self):
        mine = up.source_context({"name": "Kiss Anna", "role": "Beszerző",
                                  "responsibilities": "Szállítói szerződések",
                                  "tasks": ["Ajánlatkérés"], "address": "informal",
                                  "style": "concise"}, "Hungarian")
        self.assertEqual((mine["origin"], mine["source_path"], mine["title"]),
                         ("user-profile", None, up.SOURCE_TITLES["hu"]))
        self.assertIn("- Felelősségi kör: Szállítói szerződések", mine["text"])
        self.assertIn("- Gyakori feladatok: Ajánlatkérés", mine["text"])
        self.assertNotIn("informal", mine["text"])
        self.assertIsNone(up.source_context(up.empty(), "hu"))

    def test_the_prompt_names_the_profile_passages(self):
        contexts = [{"text": "Bérczi Lemezipari Kft.", "source_path": "/d/a.docx"},
                    cp.profile_context(FACTS, 0, "hu"),
                    up.source_context({"name": "Kiss Anna"}, "hu")]
        rules = llm.profile_rules(contexts)
        self.assertIn("[#2] is the approved profile of the user's OWN organisation", rules)
        self.assertIn("[#3] is the asking user's OWN profile", rules)
        self.assertEqual(llm.profile_rules(contexts[:1]), "")
        _, citations = llm.build_context(contexts)
        self.assertEqual([c.get("origin") for c in citations],
                         [None, "company-profile", "user-profile"])
        self.assertEqual(citations[2]["title"], up.SOURCE_TITLES["hu"])


class AddressTest(unittest.TestCase):
    def test_the_users_choice_comes_before_the_interface(self):
        default = llm.address_rule("Hungarian")
        self.assertIn("'Ön'", default)
        with llm.user_background("USER x", "informal"):
            informal = llm.address_rule("Hungarian")
            self.assertIn("'ellenőrizd'", informal)
            self.assertIn("never 'Ön'", informal)
            self.assertIn("never with 'Sie'", llm.address_rule("German"))
            self.assertEqual(llm.address_rule("English"), "")
        with llm.user_background("USER x", "formal"):
            self.assertEqual(llm.address_rule("Hungarian"), default)
            self.assertIn("'De'", llm.address_rule("Danish"))
        with llm.user_background("USER x", "bogus"):
            self.assertEqual(llm.address_rule("Hungarian"), default)
        self.assertEqual(llm.address_rule("Hungarian"), default)

    def test_every_answer_prompt_follows_it(self):
        contexts = [{"text": "Visit log", "source_path": "/d/a.txt"}]
        with llm.user_background("USER x", "informal"), \
                patch.object(llm, "GENERATE", "on"), \
                patch.object(llm, "_ollama_up", return_value=True), \
                patch.object(llm, "_chat", return_value=("ok", 0, 0)) as chat:
            llm.generate("Mi a teendő?", contexts, lang="Hungarian")
            llm.generate("Mi a teendő?", contexts, lang="Hungarian", profile="hybrid")
        for call in chat.call_args_list:
            prompt = "\n".join(str(part) for part in call[0][:2])
            self.assertIn("'ellenőrizd'", prompt)
            self.assertNotIn("never the informal forms", prompt)


class OwnProfileChatTest(StandaloneHttpCase):
    def setUp(self):
        super().setUp()
        self.profiles = up.UserProfiles()
        self.profiles.save("anna", {"name": "Kiss Anna", "role": "Beszerző",
                                    "responsibilities": "Szállítói szerződések",
                                    "address": "informal"}, 0)
        for target, value in (("COMPANY", FakeCompany(FACTS)), ("USER_PROFILES", self.profiles)):
            patcher = patch.object(self.service, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, path, body):
        if path == "/rag/search_context":
            return {"contexts": [{"text": "Bérczi Lemezipari Kft., Cg. 01-09-123456",
                                  "source_path": ROOM + "/adat/level.docx",
                                  "chunk_id": "b1"}], "debug": {"retrieval": "hybrid"}}
        return {"ok": True, "contexts": [], "files": []}

    def ask(self, query, office=True, profile="grounded", user="anna"):
        seen = {}

        def generate(question, contexts, **kwargs):
            seen.update(kwargs, contexts=contexts, address=llm.address_rule("Hungarian"))
            return "Fenyőliget Fémtechnika Kft. [#1]", "fake"

        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "generate", generate)]
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        for patcher in patches:
            patcher.start()
        access = self.service.ACL.access_for(user, None, None)
        try:
            result = self.service._answer(user, ROOM + "/", query, 5, "Hungarian",
                                          access=access, profile=profile)
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        return result, seen

    def test_a_question_about_the_own_company_cites_the_profile_first(self):
        for query, profile, expected in (
                ("Mi a cégünk neve és cégjegyzékszáma?", "grounded", "Cg. 03-09-776655"),
                ("Hol van a telephelyünk?", "hybrid", "6000 Kecskemét, Ipari park 7.")):
            with self.subTest(query=query):
                result, seen = self.ask(query, profile=profile)
                first = seen["contexts"][0]
                self.assertEqual(first["origin"], "company-profile")
                self.assertIn("Cg. 03-09-776655", first["text"])
                self.assertNotIn("Fenyő Gábor", first["text"])
                self.assertEqual(seen["contexts"][1]["chunk_id"], "b1")
                cited = [c for c in result["citations"] if c.get("origin")]
                self.assertEqual([c["title"] for c in cited], [cp.SOURCE_TITLES["hu"]])
                # X29: the fake answer leaves out an asked field: the box answers from
                # the profile.
                self.assertIn(expected, result["answer"])

    def test_the_matrix_chat_gets_it_too_and_other_questions_do_not(self):
        _, seen = self.ask("Mi a cégünk cégjegyzékszáma?", office=False)
        self.assertEqual(seen["contexts"][0]["origin"], "company-profile")
        _, seen = self.ask("Mi a Bérczi Lemezipari Kft. cégjegyzékszáma?")
        self.assertFalse(any(c.get("origin") for c in seen["contexts"]))

    def test_an_unreadable_profile_gives_no_passage(self):
        with patch.object(self.service, "COMPANY", FakeCompany(OSError("gone"))):
            _, seen = self.ask("Mi a cégünk neve?")
        self.assertFalse(any(c.get("origin") for c in seen["contexts"]))

    def test_a_template_letter_is_signed_by_the_requester_and_the_company(self):
        # 34/3: the sender of a template letter; an unknown part stays empty
        access = self.service.ACL.access_for("anna", None, None)
        self.assertEqual(self.service._letter_sender(self.profiles.profile("anna"), access),
                         {"name": "Kiss Anna", "role": "Beszerző",
                          "company": "Fenyőliget Fémtechnika Kft."})
        with patch.object(self.service, "COMPANY", FakeCompany(OSError("gone"))):
            self.assertEqual(self.service._letter_sender(None, access),
                             {"name": "", "role": "", "company": ""})

    def test_a_question_about_the_user_cites_only_their_own_profile(self):
        result, seen = self.ask("Ki vagyok én, és mi a felelősségi köröm?")
        mine = seen["contexts"][0]
        self.assertEqual(mine["origin"], "user-profile")
        self.assertIn("Szállítói szerződések", mine["text"])
        self.assertIn("'ellenőrizd'", seen["address"])
        self.assertEqual([c["title"] for c in result["citations"] if c.get("origin")],
                         [up.SOURCE_TITLES["hu"]])
        _, seen = self.ask("Ki vagyok én, és mi a felelősségi köröm?", user="bob")
        self.assertFalse(any(c.get("origin") == "user-profile" for c in seen["contexts"]))
        self.assertNotIn("'ellenőrizd'", seen["address"])


# The re-run's profile (X29): three effective facts the caller may see.
RERUN_FACTS = [fact("name", "Fenyőliget Fémtechnika Kft."),
               fact("registry_number", "03-09-776655"),
               fact("site", "6000 Kecskemét, Ipari park 7.", label="Kecskemét")]


class ProfileAnswerTest(StandaloneHttpCase):
    """X29 (the .47 re-run, CP-1..CP-3 and the own profile): the profile passage reaches
    the model on every path, a source-bound answer gets no general-knowledge note, and a
    model answer that names a document's company or says nothing was found is replaced
    from the profile. The model's text is fixed here: what a real model writes is not."""

    def setUp(self):
        super().setUp()
        profiles = up.UserProfiles()
        profiles.save("anna", {"name": "Kiss Anna", "role": "Beszerző",
                               "responsibilities": "Szállítói szerződések"}, 0)
        for target, value in (("COMPANY", FakeCompany(RERUN_FACTS)),
                              ("USER_PROFILES", profiles)):
            patcher = patch.object(self.service, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.found = [{"text": "Bérczi Lemezipari Kft., Cg. 01-09-123456, ABC-123 rendszám",
                       "source_path": ROOM + "/adat/level.docx", "chunk_id": "b1"}]

    def post(self, path, body):
        if path == "/rag/search_context":
            return {"contexts": list(self.found), "debug": {"retrieval": "hybrid"}}
        return {"ok": True, "contexts": [], "files": []}

    def answer(self, query, reply, profile="hybrid", office=True):
        seen = {}

        def generate(question, contexts, **kwargs):
            seen.update(kwargs, contexts=contexts)
            return (reply(kwargs) if callable(reply) else reply), "fake"

        patches = [patch.object(self.service, "rag_post_json", self.post),
                   patch.object(llm, "generate", generate)]
        if office:
            patches += [patch.object(self.service, "APP_MODE", self.service.APP_WORKSPACE),
                        patch.object(self.service, "OFFICE_TASK", office_task.settings(
                            {"ADAPTER_OFFICE_AGENT": "on"}))]
        for patcher in patches:
            patcher.start()
        access = self.service.ACL.access_for("anna", None, None)
        try:
            result = self.service._answer("anna", ROOM + "/", query, 5, "Hungarian",
                                          access=access, profile=profile)
        finally:
            for patcher in reversed(patches):
                patcher.stop()
        return result, seen

    def assert_profile_answer(self, result, *values):
        body = result["answer"].split("\n---\n")[0]
        for value in values:
            self.assertIn(value, body)
        self.assertNotIn("Bérczi", body)
        self.assertNotIn("Általános tudásból", result["answer"])
        self.assertNotIn("nem hozott", body)
        self.assertIn(cp.SOURCE_TITLES["hu"],
                      [c.get("title") for c in result["citations"] if c.get("origin")])

    def test_cp1_another_companys_name_is_replaced_from_the_profile(self):
        for profile in ("grounded", "hybrid"):
            with self.subTest(profile=profile):
                result, seen = self.answer(
                    "Mi a cégünk neve és cégjegyzékszáma?",
                    "A cégünk neve Bérczi Lemezipari Kft., cégjegyzékszáma Cg. 01-09-123456 "
                    "[#2].", profile=profile)
                self.assertEqual(seen["contexts"][0]["origin"], "company-profile")
                self.assertNotEqual(seen.get("profile"), "hybrid")
                self.assert_profile_answer(result, "Fenyőliget Fémtechnika Kft.",
                                           "03-09-776655", "[#1]")
                self.assertNotIn("Kecskemét", result["answer"].split("\n---\n")[0])
                self.assertIn("answered from the profile", result["backend"])

    def test_cp2_a_hybrid_question_about_the_site_is_bound_to_the_profile(self):
        result, seen = self.answer("Hol van a telephelyünk?",
                                   "A telephelyünk: 6000 Kecskemét, Ipari park 7.")
        self.assertEqual(seen["contexts"][0]["origin"], "company-profile")
        self.assertNotEqual(seen.get("profile"), "hybrid")  # grounded: no general note
        self.assert_profile_answer(result, "6000 Kecskemét, Ipari park 7.")
        self.assertNotIn("answered from the profile", result["backend"])

    def test_cp3_a_not_found_answer_and_an_empty_search_get_the_profile(self):
        self.found = []
        query = "A cégprofilunk szerint mi a cégünk neve, cégjegyzékszáma és telephelye?"
        for profile in ("grounded", "hybrid"):
            with self.subTest(profile=profile):
                office_text = []

                def reply(kwargs):
                    office = kwargs["office"]
                    office_text.append(llm.office_not_found("Hungarian", office["drives"],
                                                            office.get("folders")))
                    return office_text[-1]

                result, seen = self.answer(query, reply, profile=profile)
                self.assertEqual([c.get("origin") for c in seen["contexts"]],
                                 ["company-profile"])
                self.assert_profile_answer(result, "Fenyőliget Fémtechnika Kft.",
                                           "03-09-776655", "6000 Kecskemét, Ipari park 7.")
                self.assertNotIn(office_text[-1], result["answer"])

    def test_a_right_answer_stays(self):
        right = ("A cégünk a Fenyőliget Fémtechnika Kft.-nek, cégjegyzékszáma 03-09-776655 "
                 "[#1].")
        result, _ = self.answer("Mi a cégünk neve és cégjegyzékszáma?", right)
        self.assertTrue(result["answer"].startswith(right))
        self.assertNotIn("answered from the profile", result["backend"])

    def test_a_field_the_caller_may_not_see_is_not_answered_for_them(self):
        hidden = [RERUN_FACTS[0], fact("site", "6000 Kecskemét", level="confidential")]
        refusal = "A keresés nem hozott a kérdéshez releváns részletet."
        with patch.object(self.service, "COMPANY", FakeCompany(hidden)):
            result, seen = self.answer("Hol van a telephelyünk?", refusal)
        self.assertNotIn("Kecskemét", seen["contexts"][0]["text"])
        self.assertNotIn("Kecskemét", result["answer"])

    def test_the_own_profile_is_bound_and_a_not_found_answer_replaced(self):
        result, seen = self.answer("Ki vagyok én, és mi a felelősségi köröm?",
                                   "A dokumentumok nem tartalmaznak információt rólad.")
        self.assertEqual(seen["contexts"][0]["origin"], "user-profile")
        self.assertNotEqual(seen.get("profile"), "hybrid")
        body = result["answer"].split("\n---\n")[0]
        self.assertIn("Szállítói szerződések", body)
        self.assertIn("[#1]", body)
        self.assertNotIn("Általános tudásból", result["answer"])
        right = "Kiss Anna vagy, beszerző; a felelősségi köröd a szállítói szerződések [#1]."
        result, _ = self.answer("Ki vagyok én, és mi a felelősségi köröm?", right)
        self.assertTrue(result["answer"].startswith(right))

    def test_the_matrix_chat_is_guarded_too(self):
        result, _ = self.answer("Mi a cégünk neve?", "Bérczi Lemezipari Kft. [#2]",
                                profile="grounded", office=False)
        self.assertIn("Fenyőliget Fémtechnika Kft.", result["answer"])
        self.assertNotIn("Bérczi", result["answer"].split("\n---\n")[0])


class TaskProfileTest(StandaloneHttpCase):
    def test_a_task_about_the_own_company_reads_the_profile(self):
        access = self.service.ACL.access_for("anna", None, None)
        with patch.object(self.service, "COMPANY", FakeCompany(FACTS)):
            texts = self.service._task_profile_texts(
                {"query": "Írj levélvázlatot a cégünk nevében; az aláírásban szerepeljen a "
                          "név, a cégjegyzékszám és a telephely."}, access, "Hungarian")
            self.assertEqual(len(texts), 1)
            title, text = texts[0]
            self.assertEqual(title, cp.SOURCE_TITLES["hu"])
            self.assertIn("user's OWN organisation", text)
            self.assertIn("Cg. 03-09-776655", text)
            self.assertNotIn("Fenyő Gábor", text)
            self.assertEqual(self.service._task_profile_texts(
                {"query": "Összesítsd a márciusi számlákat."}, access, "Hungarian"), [])
        with patch.object(self.service, "COMPANY", FakeCompany(OSError("gone"))):
            self.assertEqual(self.service._task_profile_texts(
                {"query": "Levél a cégünk nevében, aláírás névvel."}, access, "hu"), [])


if __name__ == "__main__":
    unittest.main()
